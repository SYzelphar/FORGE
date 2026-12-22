// Just enough syntax colour to read code by: comments, strings, numbers, keywords, type names, decorators
// and the names being defined. Not a parser. One pass, line by line, carrying open strings and comments over.
export type Token = "comment" | "string" | "number" | "keyword" | "type" | "decorator" | "name";
export type Piece = [text: string, token: Token | null];

interface Language {
  keywords: Set<string>;
  /** Alternation for one token at the current position, in order of precedence. */
  pattern: RegExp;
  /** What closes a construct that runs over several lines. */
  blocks: Record<string, string>;
}

const words = (s: string) => new Set(s.split(" "));
const NAME = String.raw`[A-Za-z_$][\w$]*`;
const NUMBER = String.raw`\b(?:0[xXbBoO][\da-fA-F_]+|\d[\d_]*(?:\.\d+)?(?:[eE][+-]?\d+)?)\b`;
const QUOTED = String.raw`"(?:[^"\\]|\\.)*"?|'(?:[^'\\]|\\.)*'?`;

const python: Language = {
  keywords: words("and as assert async await break case class continue def del elif else except finally for from global if import in is lambda match nonlocal not or pass raise return try while with yield True False None self cls"),
  pattern: new RegExp(String.raw`(?<comment>#.*)|(?<open>[rbfuRBFU]{0,2}(?:"""|'''))|(?<string>[rbfuRBFU]{0,2}(?:${QUOTED}))|(?<decorator>@[\w.]+)|(?<number>${NUMBER})|(?<name>${NAME})`, "gy"),
  blocks: { '"""': '"""', "'''": "'''" },
};

const cLike: Language = {
  keywords: words("abstract as async await break case catch class const continue debugger default delete do else enum export extends false finally fn for from func function go if implements import in instanceof interface let match mut namespace new null of package private protected public readonly return static struct super switch this throw true try type typeof undefined use var void while with yield"),
  pattern: new RegExp(String.raw`(?<comment>\/\/.*)|(?<open>\/\*|` + "`" + String.raw`)|(?<string>${QUOTED})|(?<decorator>@[\w.]+)|(?<number>${NUMBER})|(?<name>${NAME})`, "gy"),
  blocks: { "/*": "*/", "`": "`" },
};

const settings: Language = {
  keywords: words("true false null yes no on off"),
  pattern: new RegExp(String.raw`(?<comment>#.*)|(?<string>${QUOTED})|(?<number>${NUMBER})|(?<name>${NAME})`, "gy"),
  blocks: {},
};

const BY_EXTENSION: [RegExp, Language][] = [
  [/^(py|pyi|python)$/, python],
  [/^(jsx?|mjs|cjs|tsx?|mts|cts|javascript|typescript|go|java|kt|rs|c|h|cpp|hpp|cs|php|swift|css|scss)$/, cLike],
  [/^(toml|ya?ml|json|cfg|ini|sh|bash|rb|dockerfile|makefile)$/, settings],
];

/** `of` is a path or a language name. Prose and anything unknown stay plain. */
function languageOf(of: string | undefined): Language | null {
  const ext = of?.toLowerCase().split(/[./]/).pop() ?? "";
  return BY_EXTENSION.find(([test]) => test.test(ext))?.[1] ?? null;
}

const DEFINES = /^(def|class|function|interface|type|struct|enum|func|fn)$/;

function run(lines: string[], lang: Language, open: string | null): { pieces: Piece[][]; suspicious: number } {
  let suspicious = 0; // lines that read like code but sit inside a string
  const pieces = lines.map((line) => {
    const out: Piece[] = [];
    let at = 0;
    let previous = "";
    if (open && /^\s*(def |class |return\b|import |from \S+ import|if .*:$|for .*:$|self\.|@\w)/.test(line)) suspicious++;
    while (at < line.length) {
      if (open) {
        const end = line.indexOf(lang.blocks[open], at);
        const stop = end < 0 ? line.length : end + lang.blocks[open].length;
        out.push([line.slice(at, stop), open === "/*" ? "comment" : "string"]);
        at = stop;
        if (end >= 0) open = null;
        continue;
      }
      lang.pattern.lastIndex = at;
      const m = lang.pattern.exec(line);
      if (!m) {
        const last = out[out.length - 1];
        if (last && last[1] === null) last[0] += line[at];
        else out.push([line[at], null]);
        at++;
        continue;
      }
      const g = m.groups!;
      at += m[0].length;
      if (g.open) {
        const mark = g.open.replace(/^[a-zA-Z]+/, "");
        open = mark;
        out.push([g.open, mark === "/*" ? "comment" : "string"]);
      } else if (g.name) {
        const token = lang.keywords.has(g.name) ? "keyword" : DEFINES.test(previous) ? "name" : /^[A-Z][A-Za-z\d]*[a-z]/.test(g.name) ? "type" : null;
        out.push([g.name, token]);
        previous = g.name;
      } else out.push([m[0], g.comment ? "comment" : g.string ? "string" : g.number ? "number" : "decorator"]);
    }
    return out;
  });
  return { pieces, suspicious };
}

/**
 * Pieces for each line, or null when the language is not one we colour. A snippet can start in the middle
 * of a docstring, where every quote would be read inside out; if starting inside a string makes fewer
 * code-looking lines land in strings, that reading wins.
 */
export function highlight(lines: string[], of: string | undefined): Piece[][] | null {
  const lang = languageOf(of);
  if (!lang) return null;
  const normal = run(lines, lang, null);
  if (lang !== python || !normal.suspicious) return normal.pieces;
  const inside = run(lines, lang, '"""');
  return inside.suspicious < normal.suspicious ? inside.pieces : normal.pieces;
}
