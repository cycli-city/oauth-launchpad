import type { ReactNode } from "react";

/**
 * Renders the little Markdown that guide text uses: `code`, **bold**, bullets and paragraphs. It
 * builds React nodes and never HTML, because this text is written by a model from web pages.
 */
export function RichText({ text, after }: { text: string; after?: ReactNode }) {
  const blocks: { list: boolean; lines: string[] }[] = [];
  for (const line of text.split("\n")) {
    const bullet = /^\s*[-*] +(.*)$/.exec(line);
    const last = blocks.at(-1);
    if (!line.trim()) {
      blocks.push({ list: false, lines: [] });
    } else if (bullet) {
      if (last?.list) last.lines.push(bullet[1]!);
      else blocks.push({ list: true, lines: [bullet[1]!] });
    } else if (last && !last.list) {
      last.lines.push(line.trim());
    } else {
      blocks.push({ list: false, lines: [line.trim()] });
    }
  }
  const filled = blocks.filter((b) => b.lines.length > 0);
  return (
    <div className="space-y-2.5 break-words">
      {filled.map((block, index) => {
        const tail = index === filled.length - 1 ? after : null;
        return block.list ? (
          <ul key={index} className="list-disc space-y-1 pl-5 marker:text-ink-3">
            {block.lines.map((line, i) => (
              <li key={i}>
                <Inline text={line} />
                {i === block.lines.length - 1 && tail}
              </li>
            ))}
          </ul>
        ) : (
          <p key={index}>
            <Inline text={block.lines.join(" ")} />
            {tail}
          </p>
        );
      })}
    </div>
  );
}

export function Inline({ text }: { text: string }) {
  return text.split(/(`[^`]+`|\*\*[^*]+\*\*)/).map((part, index) => {
    if (part.startsWith("`") && part.length > 2) {
      return (
        <code key={index} className="rounded bg-sunk px-1 py-0.5 font-mono text-[0.86em]">
          {part.slice(1, -1)}
        </code>
      );
    }
    if (part.startsWith("**") && part.length > 4) {
      return <strong key={index}>{part.slice(2, -2)}</strong>;
    }
    return part;
  });
}
