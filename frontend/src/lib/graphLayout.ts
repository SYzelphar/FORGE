// Layout for the code map: files are bodies, folders are plates that hold them, dependencies are springs.
// Deterministic on purpose (no randomness): the same repository always settles into the same picture, so
// people can remember where things are.
import type { RepoGraph } from "../types/api";
import { countKinds, fileKind, type FileKind } from "./fileKind";

export interface Body {
  path: string;
  name: string;
  group: number;
  r: number;
  x: number;
  y: number;
  vx: number;
  vy: number;
  usedBy: number;
  uses: number;
  lines: number;
  symbols: number;
  pinned: boolean;
  kind: FileKind;
  /** Has symbols or dependencies. Plain documents and config are drawn small and packed close. */
  code: boolean;
}

export interface Spring {
  source: number;
  target: number;
  weight: number;
}

export interface Plate {
  label: string;
  members: number[];
  /** What most of its files are. */
  kind: FileKind;
}

export interface Layout {
  bodies: Body[];
  springs: Spring[];
  plates: Plate[];
  index: Map<string, number>;
  neighbours: Set<number>[];
}

const GOLDEN = Math.PI * (3 - Math.sqrt(5));

/** Folders to draw. A folder holding too much of the repository is split into its subfolders. */
function groupByFolder(paths: string[]): Map<string, string[]> {
  const groups = new Map<string, string[]>();
  const limit = Math.max(12, paths.length * 0.3);
  const place = (members: string[], prefix: string, depth: number) => {
    const byFolder = new Map<string, string[]>();
    for (const path of members) {
      const folders = path.split("/").slice(0, -1);
      const key = folders.length > depth ? folders.slice(0, depth + 1).join("/") : prefix;
      byFolder.set(key, [...(byFolder.get(key) ?? []), path]);
    }
    for (const [key, group] of byFolder) {
      const canSplit = key !== prefix && group.some((p) => p.split("/").length - 1 > depth + 1);
      const onlyPassThrough = canSplit && group.every((p) => p.split("/").length - 1 > depth + 1);
      if (canSplit && depth < 5 && (group.length > limit || onlyPassThrough)) place(group, key, depth + 1);
      else groups.set(key, [...(groups.get(key) ?? []), ...group]);
    }
  };
  place(paths, "", 0);
  return groups;
}

export function createLayout(graph: RepoGraph): Layout {
  const byPath = new Map(graph.nodes.map((n) => [n.path, n]));
  const weight = (paths: string[]) => paths.reduce((sum, p) => sum + byPath.get(p)!.used_by * 2 + byPath.get(p)!.uses, 0);
  const folders = Array.from(groupByFolder(graph.nodes.map((n) => n.path)), ([label, paths]) => ({ label, paths, weight: weight(paths) }))
    .sort((a, b) => b.weight - a.weight || b.paths.length - a.paths.length || a.label.localeCompare(b.label));
  const bodies: Body[] = [];
  const plates: Plate[] = [];
  const index = new Map<string, number>();
  let ring = 0;
  folders.forEach(({ label, paths }, g) => {
    // The most depended-on folder in the middle, the rest spiralling outwards.
    const spread = 26 * Math.sqrt(paths.length) + 40;
    const angle = g * GOLDEN;
    const distance = g === 0 ? 0 : (ring += spread * 0.55);
    const cx = Math.cos(angle) * distance * 1.5;
    const cy = Math.sin(angle) * distance;
    const members: number[] = [];
    // The most used file sits at the centre of its folder.
    paths
      .map((p) => byPath.get(p)!)
      .sort((a, b) => b.used_by - a.used_by || b.lines - a.lines || a.path.localeCompare(b.path))
      .forEach((n, i) => {
        const at = i * GOLDEN;
        const code = n.symbols > 0 || n.used_by > 0 || n.uses > 0;
        const d = (code ? 40 : 18) * Math.sqrt(i);
        index.set(n.path, bodies.length);
        members.push(bodies.length);
        bodies.push({
          path: n.path, name: n.path.split("/").pop() ?? n.path, group: g,
          r: code ? 5 + Math.min(13, Math.sqrt(n.lines) / 2.8) : 3.5 + Math.min(2.5, Math.sqrt(n.lines) / 9),
          x: cx + Math.cos(at) * d, y: cy + Math.sin(at) * d, vx: 0, vy: 0,
          usedBy: n.used_by, uses: n.uses, lines: n.lines, symbols: n.symbols, pinned: false, code, kind: fileKind(n.path),
        });
      });
    plates.push({ label: label || "top level", members, kind: countKinds(paths).reduce((a, b) => (b.count > a.count ? b : a)).kind });
  });
  const neighbours = bodies.map(() => new Set<number>());
  const springs: Spring[] = [];
  for (const e of graph.edges) {
    const source = index.get(e.source);
    const target = index.get(e.target);
    if (source === undefined || target === undefined) continue;
    springs.push({ source, target, weight: e.imports + e.calls });
    neighbours[source].add(target);
    neighbours[target].add(source);
  }
  const layout = { bodies, springs, plates, index, neighbours };
  for (let i = 0, heat = 1; i < 260; i++, heat *= 0.984) step(layout, heat);
  return layout;
}

/** One tick. `heat` runs from 1 (just disturbed) towards 0 (at rest). */
export function step(layout: Layout, heat: number): void {
  const { bodies, springs, plates } = layout;
  for (const s of springs) {
    const a = bodies[s.source];
    const b = bodies[s.target];
    const dx = b.x - a.x;
    const dy = b.y - a.y;
    const d = Math.hypot(dx, dy) || 1;
    const same = a.group === b.group;
    const pull = ((d - (same ? 78 : 190)) / d) * (same ? 0.02 : 0.006) * heat;
    a.vx += dx * pull; a.vy += dy * pull;
    b.vx -= dx * pull; b.vy -= dy * pull;
  }
  const centres = plates.map((p) => {
    let x = 0, y = 0;
    for (const m of p.members) { x += bodies[m].x; y += bodies[m].y; }
    return { x: x / p.members.length, y: y / p.members.length, r: 0 };
  });
  plates.forEach((plate, g) => {
    const c = centres[g];
    const m = plate.members;
    for (let i = 0; i < m.length; i++) {
      const a = bodies[m[i]];
      a.vx += (c.x - a.x) * 0.018 * heat;
      a.vy += (c.y - a.y) * 0.018 * heat;
      for (let j = i + 1; j < m.length; j++) {
        const b = bodies[m[j]];
        let dx = b.x - a.x;
        const dy = b.y - a.y;
        if (dx === 0 && dy === 0) dx = 0.1;
        const d2 = dx * dx + dy * dy;
        const d = Math.sqrt(d2);
        // Code gets room for its name underneath; everything else sits close.
        const gap = a.r + b.r + (a.code && b.code ? 30 : a.code || b.code ? 20 : 7);
        // Soft charge at a distance, firm contact up close so files never overlap.
        const push = ((a.code && b.code ? 420 : 40) / Math.max(d2, 60)) * heat + (d < gap ? (gap - d) * 0.16 : 0);
        const ux = dx / d, uy = dy / d;
        a.vx -= ux * push; a.vy -= uy * push;
        b.vx += ux * push; b.vy += uy * push;
      }
    }
  });
  for (const b of bodies) {
    if (b.pinned) { b.vx = 0; b.vy = 0; continue; }
    b.vx *= 0.7; b.vy *= 0.7;
    b.x += b.vx; b.y += b.vy;
  }
  // Plates keep clear of each other and drift towards the middle; the map is wider than it is tall.
  plates.forEach((p, g) => {
    for (const m of p.members) centres[g].r = Math.max(centres[g].r, Math.hypot(bodies[m].x - centres[g].x, bodies[m].y - centres[g].y) + bodies[m].r);
    centres[g].r += 25;
  });
  const shift = centres.map((c) => ({ x: -c.x * 0.03 * heat, y: -c.y * 0.045 * heat }));
  for (let i = 0; i < centres.length; i++) {
    for (let j = i + 1; j < centres.length; j++) {
      const dx = centres[j].x - centres[i].x || 0.1;
      const dy = centres[j].y - centres[i].y;
      const d = Math.hypot(dx, dy);
      const gap = centres[i].r + centres[j].r;
      if (d >= gap) continue;
      const push = ((gap - d) / d) * 0.22;
      // The larger plate yields less.
      const share = plates[j].members.length / (plates[i].members.length + plates[j].members.length);
      shift[i].x -= dx * push * share; shift[i].y -= dy * push * share;
      shift[j].x += dx * push * (1 - share); shift[j].y += dy * push * (1 - share);
    }
  }
  for (const b of bodies) if (!b.pinned) { b.x += shift[b.group].x; b.y += shift[b.group].y; }
}

/** Convex hull (monotone chain), used to draw a folder's plate around its files. */
export function hull(points: [number, number][]): [number, number][] {
  if (points.length < 3) return points;
  const p = [...points].sort((a, b) => a[0] - b[0] || a[1] - b[1]);
  const cross = (o: [number, number], a: [number, number], b: [number, number]) => (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0]);
  const half = (pts: [number, number][]) => {
    const out: [number, number][] = [];
    for (const q of pts) {
      while (out.length >= 2 && cross(out[out.length - 2], out[out.length - 1], q) <= 0) out.pop();
      out.push(q);
    }
    out.pop();
    return out;
  };
  return [...half(p), ...half(p.reverse())];
}
