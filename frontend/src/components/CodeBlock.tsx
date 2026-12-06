// Line-numbered code. Every snippet in FORGE shares one gutter width and line height so evidence from
// different files compares at the same scale.
import { cx } from "./ui";

export function CodeBlock({
  content,
  startLine = 1,
  maxLines,
  highlight,
  className,
}: {
  content: string;
  startLine?: number;
  maxLines?: number;
  highlight?: [number, number] | null;
  className?: string;
}) {
  const lines = content.split("\n");
  const shown = maxLines ? lines.slice(0, maxLines) : lines;
  return (
    <div className={cx("overflow-x-auto rounded-md border border-seam bg-iron-950 py-2 font-mono text-xs leading-[1.6]", className)}>
      <table className="border-collapse">
        <tbody>
          {shown.map((line, i) => {
            const number = startLine + i;
            const marked = highlight && number >= highlight[0] && number <= highlight[1];
            return (
              <tr key={number} className={marked ? "bg-forge/10" : undefined}>
                <td className="w-[5ch] min-w-[5ch] pr-3 pl-2 text-right align-top text-ash-500 select-none">{number}</td>
                <td className="pr-4 whitespace-pre text-ash-100">{line || " "}</td>
              </tr>
            );
          })}
        </tbody>
      </table>
      {maxLines && lines.length > maxLines && (
        <p className="px-2 pt-1 text-2xs text-ash-500">… {lines.length - maxLines} more lines</p>
      )}
    </div>
  );
}
