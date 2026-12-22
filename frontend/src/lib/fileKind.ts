// What a file is: implementation, test, documentation, or config. One colour each, everywhere a file is
// named (map, lists, citations, evidence), so an answer resting on docs never looks like one resting on code.
// Tests and docs follow the backend's rules (backend/app/retrieval/source_roles.py), which rank code first;
// config is split out here because on a map it reads as neither.
export type FileKind = "code" | "test" | "doc" | "config";

export const FILE_KINDS: { kind: FileKind; label: string }[] = [
  { kind: "code", label: "Code" },
  { kind: "test", label: "Tests" },
  { kind: "doc", label: "Docs" },
  { kind: "config", label: "Config" },
];

/** For a sentence: "in a test file". */
export const kindNoun: Record<FileKind, string> = { code: "code", test: "test", doc: "documentation", config: "config" };

export const kindBg: Record<FileKind, string> = { code: "bg-file-code", test: "bg-file-test", doc: "bg-file-doc", config: "bg-file-config" };
export const kindText: Record<FileKind, string> = { code: "text-file-code", test: "text-file-test", doc: "text-file-doc", config: "text-file-config" };

const TEST = /(^|\/)(tests?|testing|__tests__|spec)\/|(^|\/)(test_[^/]*|[^/]*_test\.py|conftest\.py|[^/]*\.(test|spec)\.[jt]sx?)$/;
const DOC = /(^|\/)(docs?|documentation)\/|\.(md|rst|txt|adoc)$/i;
const CONFIG = /\.(toml|ya?ml|json|cfg|ini)$|(^|\/)(requirements[^/]*\.txt|dockerfile|makefile|procfile)$/i;

export function fileKind(path: string): FileKind {
  if (TEST.test(path)) return "test";
  if (/(^|\/)requirements[^/]*\.txt$/i.test(path)) return "config";
  if (DOC.test(path)) return "doc";
  return CONFIG.test(path) ? "config" : "code";
}

/** How many of each kind, in the fixed order, leaving out kinds that are not there. */
export function countKinds(paths: Iterable<string>): { kind: FileKind; label: string; count: number }[] {
  const counts = new Map<FileKind, number>();
  for (const path of paths) counts.set(fileKind(path), (counts.get(fileKind(path)) ?? 0) + 1);
  return FILE_KINDS.map((k) => ({ ...k, count: counts.get(k.kind) ?? 0 })).filter((k) => k.count > 0);
}
