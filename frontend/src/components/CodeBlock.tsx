// Line-numbered code. Every snippet in FORGE shares one gutter width and line height so evidence from
// different files compares at the same scale.
import { useEffect, useRef } from "react";
import { cx } from "./ui";

type Range = [number, number];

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
  /** One range or several (e.g. every stack-trace frame that falls inside this snippet). */
  highlight?: Range | Range[] | null;
  className?: string;
}) {
  const lines = content.split("\n");
  const shown = maxLines ? lines.slice(0, maxLines) : lines;
  const ranges: Range[] = !highlight ? [] : typeof highlight[0] === "number" ? [highlight as Range] : (highlight as Range[]);
  const marked = (n: number) => ranges.some(([a, b]) => n >= a && n <= b);
  const firstMarked = ranges.length ? Math.min(...ranges.map((r) => r[0])) : null;

  const box = useRef<HTMLDivElement>(null);
  const firstRow = useRef<HTMLTableRowElement>(null);
  // Bring the highlighted lines into view inside this box only (never scrolls the page itself).
  useEffect(() => {
    const container = box.current;
    const row = firstRow.current;
    if (!container || !row || container.scrollHeight <= container.clientHeight) return;
    container.scrollTop += row.getBoundingClientRect().top - container.getBoundingClientRect().top - 32;
  }, [firstMarked]);

  return (
    <div ref={box} className={cx("overflow-x-auto rounded-md border border-seam bg-iron-950 py-2 font-mono text-xs leading-[1.6]", className)}>
      <table className="border-collapse">
        <tbody>
          {shown.map((line, i) => {
            const number = startLine + i;
            const isMarked = marked(number);
            return (
              // Selection-blue tint, not forge orange: orange means "being worked now" (DESIGN.md, Heat Rule).
              <tr key={number} ref={number === firstMarked ? firstRow : undefined} className={isMarked ? "bg-steel/12" : undefined}>
                <td className={cx("w-[5ch] min-w-[5ch] pr-3 pl-2 text-right align-top select-none", isMarked ? "text-steel" : "text-ash-500")}>{number}</td>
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
