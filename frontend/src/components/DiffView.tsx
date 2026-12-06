// Unified diff viewer for FORGE's proposed fixes. The diff text is computed by the backend (difflib)
// from a snippet that was verified to exist in the file; this only renders it.
import { cx } from "./ui";

interface DiffLine {
  kind: "add" | "del" | "ctx" | "hunk" | "meta";
  text: string;
  oldNo?: number;
  newNo?: number;
}

function parse(diff: string): DiffLine[] {
  const out: DiffLine[] = [];
  let oldNo = 0;
  let newNo = 0;
  for (const raw of diff.replace(/\n$/, "").split("\n")) {
    if (raw.startsWith("---") || raw.startsWith("+++")) {
      out.push({ kind: "meta", text: raw });
    } else if (raw.startsWith("@@")) {
      const match = /@@ -(\d+)(?:,\d+)? \+(\d+)/.exec(raw);
      oldNo = match ? Number(match[1]) : 0;
      newNo = match ? Number(match[2]) : 0;
      out.push({ kind: "hunk", text: raw });
    } else if (raw.startsWith("+")) {
      out.push({ kind: "add", text: raw.slice(1), newNo: newNo++ });
    } else if (raw.startsWith("-")) {
      out.push({ kind: "del", text: raw.slice(1), oldNo: oldNo++ });
    } else {
      out.push({ kind: "ctx", text: raw.slice(1), oldNo: oldNo++, newNo: newNo++ });
    }
  }
  return out;
}

export function DiffView({ diff }: { diff: string }) {
  const lines = parse(diff);
  return (
    <div className="relative overflow-x-auto rounded-md border border-seam bg-iron-950 font-mono text-xs leading-[1.6]">
      <table className="w-full border-collapse">
        <tbody>
          {lines.map((line, i) => (
            <tr
              key={i}
              className={cx(
                line.kind === "add" && "bg-diff-add/12",
                line.kind === "del" && "bg-crack/12",
                line.kind === "hunk" && "bg-iron-850",
              )}
            >
              <td className="w-[5ch] pr-2 pl-2 text-right text-ash-500 select-none">{line.oldNo ?? ""}</td>
              <td className="w-[5ch] pr-2 text-right text-ash-500 select-none">{line.newNo ?? ""}</td>
              <td
                aria-hidden
                className={cx("w-4 text-center select-none", line.kind === "add" ? "text-diff-add" : line.kind === "del" ? "text-crack" : "text-ash-500")}
              >
                {line.kind === "add" ? "+" : line.kind === "del" ? "−" : ""}
              </td>
              <td className={cx("pr-4 whitespace-pre", line.kind === "meta" || line.kind === "hunk" ? "text-ash-500" : "text-ash-100")}>
                {line.kind === "add" && <span className="sr-only">added: </span>}
                {line.kind === "del" && <span className="sr-only">removed: </span>}
                {line.text || " "}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
