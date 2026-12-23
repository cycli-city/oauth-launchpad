import type { Cited, Guide } from "@/lib/schema";

import { CopyButton } from "./copy-button";
import { Cite } from "./evidence";
import { Inline } from "./rich-text";
import { ScrollArea } from "./scroll-area";

function endpoint(cited: Cited | null): string | null {
  return /https:\/\/[^\s"'`)]+/.exec(cited?.text ?? "")?.[0]?.replace(/[.,;]$/, "") ?? null;
}

function short(url: string): string {
  return url.replace(/^https:\/\//, "");
}

export function OAuthReference({ guide }: { guide: Guide }) {
  const { oauth, scopes, provider } = guide;
  const authorize = endpoint(oauth.authorization_endpoint);
  const token = endpoint(oauth.token_endpoint);
  const rows: [string, Cited | null][] = [
    ["Authorization endpoint", oauth.authorization_endpoint],
    ["Token endpoint", oauth.token_endpoint],
    ["Revocation endpoint", oauth.revocation_endpoint],
    ["PKCE", oauth.pkce],
    ["Client authentication", oauth.client_authentication],
    ["Access token lifetime", oauth.access_token_lifetime],
    ["Refresh tokens", oauth.refresh_tokens],
  ];
  return (
    <div className="space-y-10">
      {authorize && token && (
        <Flow
          provider={provider.name}
          authorize={authorize}
          token={token}
          pkce={oauth.pkce !== null}
          refresh={oauth.refresh_tokens !== null}
        />
      )}
      <dl className="divide-y divide-line border-y border-line">
        {rows.map(([label, cited]) => {
          const url = endpoint(cited);
          return (
            <div key={label} className="grid gap-x-8 gap-y-1 py-3 md:grid-cols-[18rem_1fr]">
              <dt className="font-medium">{label}</dt>
              <dd className="flex min-w-0 items-start gap-1 text-ink-2">
                {cited ? (
                  <span className="min-w-0 break-words">
                    <Inline text={cited.text} />
                    <Cite ids={cited.claim_ids} />
                  </span>
                ) : (
                  <span className="text-ink-3">Not established</span>
                )}
                {url && (
                  <CopyButton
                    text={url}
                    label={`Copy ${label.toLowerCase()}`}
                    className="rounded p-1.5 text-ink-3 hover:bg-sunk hover:text-ink"
                  />
                )}
              </dd>
            </div>
          );
        })}
        <div className="grid gap-x-8 gap-y-1 py-3 md:grid-cols-[18rem_1fr]">
          <dt className="font-medium">Redirect URI rules</dt>
          <dd className="text-ink-2">
            {oauth.redirect_rules.length ? (
              <ul className="list-disc space-y-1 pl-5 marker:text-ink-3">
                {oauth.redirect_rules.map((rule) => (
                  <li key={rule.text}>
                    <Inline text={rule.text} />
                    <Cite ids={rule.claim_ids} />
                  </li>
                ))}
              </ul>
            ) : (
              <span className="text-ink-3">Not established</span>
            )}
          </dd>
        </div>
      </dl>
      {scopes.length > 0 && (
        <div>
          <h3 className="font-semibold">Scopes</h3>
          <div className="mt-3">
            <ScrollArea label="Scopes">
            <table className="w-full min-w-xl text-left">
              <thead className="border-b border-line-strong text-sm text-ink-3">
                <tr>
                  <th className="py-2 pr-6 font-medium">Scope</th>
                  <th className="py-2 pr-6 font-medium">What it is for</th>
                  <th className="py-2 font-medium">Sensitivity</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-line border-b border-line">
                {scopes.map((scope) => (
                  <tr key={scope.name} className="align-top">
                    <td className="max-w-72 py-2.5 pr-6 font-mono text-[0.8125rem] break-all">
                      {scope.name}
                    </td>
                    <td className="py-2.5 pr-6 text-ink-2">
                      <Inline text={scope.purpose} />
                      <Cite ids={scope.claim_ids} />
                    </td>
                    <td className="py-2.5">
                      {
                        {
                          standard: "Standard",
                          elevated: "Sensitive",
                          restricted: "Restricted",
                          unknown: "Not stated",
                        }[scope.sensitivity]
                      }
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
            </ScrollArea>
          </div>
        </div>
      )}
    </div>
  );
}

interface Message {
  from: number;
  to: number;
  label: string;
  code?: string;
}

/** The authorization code flow with this provider's real addresses on it. */
function Flow({
  provider,
  authorize,
  token,
  pkce,
  refresh,
}: {
  provider: string;
  authorize: string;
  token: string;
  pkce: boolean;
  refresh: boolean;
}) {
  const lanes = ["Your user", "Your app", provider];
  const messages: Message[] = [
    { from: 0, to: 1, label: "Presses Connect" },
    {
      from: 1,
      to: 2,
      label: `Redirect with client id, scopes, state${pkce ? " and a PKCE challenge" : ""}`,
      code: short(authorize),
    },
    { from: 0, to: 2, label: "Signs in and approves" },
    { from: 2, to: 1, label: "Redirects back with a one-time code and the same state" },
    {
      from: 1,
      to: 2,
      label: `Swap the code and your secret${pkce ? " and the PKCE verifier" : ""} for tokens`,
      code: short(token),
    },
    ...(refresh
      ? [{ from: 1, to: 2, label: "Later: swap the refresh token for a new one", code: short(token) }]
      : []),
  ];
  return (
    <figure>
      <figcaption className="font-semibold">How the connection works</figcaption>
      <div className="panel mt-3 px-3 py-4 sm:px-6">
        <div className="grid grid-cols-3 text-center text-sm font-medium" aria-hidden>
          {lanes.map((lane) => (
            <span key={lane}>{lane}</span>
          ))}
        </div>
        <ol className="relative mt-3">
          <div className="pointer-events-none absolute inset-0 grid grid-cols-3" aria-hidden>
            {lanes.map((lane) => (
              <span key={lane} className="mx-auto w-px bg-line" />
            ))}
          </div>
          {messages.map((m, index) => {
            const left = Math.min(m.from, m.to);
            const width = Math.abs(m.to - m.from);
            const right = m.to > m.from;
            return (
              <li key={index} className="relative py-2.5 text-sm">
                <span className="sr-only">
                  {lanes[m.from]} to {lanes[m.to]}:{" "}
                </span>
                <div
                  className="text-center"
                  style={{
                    marginLeft: `calc(${left} * 100% / 3 + 100% / 6)`,
                    width: `calc(${width} * 100% / 3)`,
                  }}
                >
                  <span className="inline-block bg-panel px-1.5 leading-snug text-ink-2">
                    {index + 1}. {m.label}
                    {m.code && (
                      <span className="block font-mono text-xs break-all text-ink">{m.code}</span>
                    )}
                  </span>
                  <div className="relative mt-1 h-px bg-ink-2" aria-hidden>
                    <span
                      className={`absolute -top-[3.5px] size-2 rotate-45 border-ink-2 ${
                        right ? "right-0 border-t border-r" : "left-0 border-b border-l"
                      }`}
                    />
                  </div>
                </div>
              </li>
            );
          })}
        </ol>
      </div>
    </figure>
  );
}
