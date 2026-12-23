"""The Anthropic loop against canned API responses, and the local tool server over real HTTP."""

import itertools
import json

import anthropic
import httpx
import httpx2
import pytest
from pydantic import BaseModel

from launchpad.agents.synthesis import Draft
from launchpad.llm.anthropic_gateway import AnthropicGateway
from launchpad.llm.claude_code_gateway import _failure, _hits, _ToolServer
from launchpad.llm.gateway import AgentTask, ModelError, Tool, ToolRefusal, strict_schema


def message(content, stop_reason, **usage):
    return {
        "id": "msg_1",
        "type": "message",
        "role": "assistant",
        "model": "test-model",
        "content": content,
        "stop_reason": stop_reason,
        "stop_sequence": None,
        "usage": {"input_tokens": 10, "output_tokens": 5, **usage},
    }


def gateway(responses, seen):
    queue = list(responses)

    def handler(request):
        seen.append(json.loads(request.content))
        item = queue.pop(0)
        return httpx2.Response(item.pop("_status", 200), json=item)

    client = anthropic.AsyncAnthropic(
        api_key="test",
        max_retries=0,
        http_client=anthropic.DefaultAsyncHttpxClient(transport=httpx2.MockTransport(handler)),
    )
    return AnthropicGateway(client, "test-model")


class EchoInput(BaseModel):
    text: str


async def echo(args):
    if args.text == "bad":
        raise ToolRefusal("that is refused")
    return f"echo {args.text}"


ECHO = Tool("echo", "Echo.", EchoInput, echo)


def task(**extra):
    return AgentTask(
        **{
            "name": "t",
            "system": "s",
            "prompt": "p",
            "tools": [ECHO],
            "max_turns": 5,
            **extra,
        }
    )


def call(id, **input):
    return {"type": "tool_use", "id": id, "name": "echo", "input": input}


async def test_parallel_calls_answered_in_one_message_with_errors_marked():
    seen = []
    result = await gateway(
        [
            message([call("t1", text="hi"), call("t2", text="bad"), call("t3")], "tool_use"),
            message([{"type": "text", "text": "done"}], "end_turn"),
        ],
        seen,
    ).run_agent(task())
    assert result.ended == "finished"
    assert result.final_text == "done"
    assert result.usage.turns == 2
    answers = seen[1]["messages"][-1]
    assert answers["role"] == "user"
    assert [(b["tool_use_id"], b["is_error"]) for b in answers["content"]] == [
        ("t1", False),
        ("t2", True),
        ("t3", True),
    ]
    assert "Invalid input" in answers["content"][2]["content"]


async def test_history_is_append_only():
    seen = []
    turns = [message([call(f"t{i}", text="x")], "tool_use") for i in range(3)]
    end = message([{"type": "text", "text": "ok"}], "end_turn")
    await gateway([*turns, end], seen).run_agent(task())

    def prefix(body):
        return [{k: v for k, v in m.items() if k != "cache_control"} for m in body["messages"]]

    for earlier, later in itertools.pairwise(seen):
        assert prefix(later)[: len(earlier["messages"])] == prefix(earlier)
        assert later["system"] == earlier["system"]
        assert later["tools"] == earlier["tools"]


async def test_turn_limit_ends_the_loop():
    seen = []
    result = await gateway(
        [message([call(f"t{i}", text="x")], "tool_use") for i in range(2)], seen
    ).run_agent(task(max_turns=2))
    assert result.ended == "turn_limit"


async def test_paused_search_turn_is_resumed_and_hits_reported():
    seen, reported = [], []

    async def on_search(query, hits):
        reported.append((query, [h.url for h in hits]))

    search = [
        {
            "type": "server_tool_use",
            "id": "srv1",
            "name": "web_search",
            "input": {"query": "acme oauth"},
        },
        {
            "type": "web_search_tool_result",
            "tool_use_id": "srv1",
            "content": [
                {
                    "type": "web_search_result",
                    "title": "Docs",
                    "url": "https://acme.com/docs",
                    "encrypted_content": "x",
                    "page_age": None,
                }
            ],
        },
    ]
    result = await gateway(
        [message(search, "pause_turn"), message([{"type": "text", "text": "ok"}], "end_turn")],
        seen,
    ).run_agent(task(max_searches=2, on_search=on_search))
    assert result.ended == "finished"
    assert reported == [("acme oauth", ["https://acme.com/docs"])]
    # Resuming a paused turn must not add a user message.
    assert seen[1]["messages"][-1]["role"] == "assistant"


async def test_truncated_turn_runs_no_tools():
    with pytest.raises(ModelError, match="max_tokens") as caught:
        await gateway([message([call("t1", text="x")], "max_tokens")], []).run_agent(task())
    assert caught.value.retryable


@pytest.mark.parametrize(("status", "retryable"), [(401, False), (429, True), (529, True)])
async def test_api_errors_say_whether_to_retry(status, retryable):
    body = {"_status": status, "type": "error", "error": {"type": "x", "message": "secret detail"}}
    with pytest.raises(ModelError) as caught:
        await gateway([body], []).run_agent(task())
    assert caught.value.retryable is retryable
    assert "secret detail" not in str(caught.value)


def test_output_schema_is_closed_and_has_no_unions():
    schema = strict_schema(Draft)
    unions = []

    def visit(node):
        if isinstance(node, dict):
            if node.get("type") == "object":
                assert node["additionalProperties"] is False
                assert set(node["required"]) == set(node["properties"])
            unions.extend(k for k in ("anyOf", "oneOf") if k in node)
            for value in node.values():
                visit(value)
        elif isinstance(node, list):
            for value in node:
                visit(value)

    visit(schema)
    assert unions == []
    # A property that happens to be called "title" must survive the clean-up of schema titles.
    assert "title" in schema["$defs"]["DraftStep"]["properties"]


async def test_tool_server_speaks_mcp_and_forgets_finished_tasks():
    server = _ToolServer()
    await server.start()
    secret = server.register({"echo": ECHO})
    url = f"http://127.0.0.1:{server.port}/{secret}"

    async def rpc(method, params=None):
        async with httpx.AsyncClient(trust_env=False) as client:
            body = {"jsonrpc": "2.0", "id": 1, "method": method, "params": params or {}}
            return await client.post(url, json=body)

    try:
        started = await rpc("initialize", {"protocolVersion": "2025-06-18"})
        assert started.json()["result"]["protocolVersion"] == "2025-06-18"
        listed = (await rpc("tools/list")).json()["result"]["tools"]
        assert [t["name"] for t in listed] == ["echo"]
        good = (await rpc("tools/call", {"name": "echo", "arguments": {"text": "hi"}})).json()
        assert good["result"] == {
            "content": [{"type": "text", "text": "echo hi"}],
            "isError": False,
        }
        bad = (await rpc("tools/call", {"name": "echo", "arguments": {"text": "bad"}})).json()
        assert bad["result"]["isError"] is True
        server.release(secret)
        assert (await rpc("tools/list")).status_code == 404
    finally:
        await server.stop()


def test_search_results_are_read_from_cli_output():
    text = 'Results for query: "x"\n\nLinks: [{"title":"A","url":"https://a.com"}]\n\nSummary'
    assert [h.url for h in _hits([{"type": "text", "text": text}])] == ["https://a.com"]
    assert _hits("Links: [not json]\n") == []


@pytest.mark.parametrize(
    ("said", "expected", "retryable"),
    [
        ("You've hit your limit · resets 3pm", "usage limit", False),
        ("Invalid credentials at /home/me/.claude", "not signed in", False),
        ("Something odd", "stopped with an error", True),
    ],
)
def test_cli_failures_are_explained_without_leaking_its_output(said, expected, retryable):
    error = _failure({"is_error": True, "result": said})
    assert expected in str(error)
    assert error.retryable is retryable
    assert "/home" not in str(error)
