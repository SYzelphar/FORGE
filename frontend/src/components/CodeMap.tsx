// The repository as a live map: one ingot per file (sized by lines, brighter the more it is used), one
// plate per folder, and the resolved imports and calls between them. Browsing, a file's colour says what it
// is (code, test, doc, config). Watching a run, that colour drains away and only what FORGE is doing is
// coloured, so the two vocabularies are never on screen together (DESIGN.md, Code map).
import { Minus, Plus, Scan } from "lucide-react";
import { useEffect, useMemo, useRef, useState, type KeyboardEvent, type PointerEvent } from "react";
import { createLayout, hull, step, type Layout } from "../lib/graphLayout";
import { FILE_KINDS, type FileKind } from "../lib/fileKind";
import { reducedMotion } from "../lib/motion";
import type { RepoGraph } from "../types/api";
import { cx } from "./ui";

/** hot: being read now; read: retrieved earlier; cited: the final answer rests on it; seen: read, not cited. */
export type Mark = "hot" | "read" | "cited" | "seen";

type RGB = [number, number, number];

const NO_MARKS: ReadonlyMap<string, Mark> = new Map();
const MIN_ZOOM = 0.35;
const MAX_ZOOM = 4;

function token(name: string): RGB {
  const hex = getComputedStyle(document.documentElement).getPropertyValue(`--color-${name}`).trim().replace("#", "");
  return [0, 2, 4].map((i) => parseInt(hex.slice(i, i + 2), 16)) as RGB;
}
const rgba = (c: RGB, a = 1) => `rgba(${c[0] | 0},${c[1] | 0},${c[2] | 0},${a})`;
const mix = (a: RGB, b: RGB, t: number): RGB => [a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t, a[2] + (b[2] - a[2]) * t];

interface Look {
  colour: RGB;
  alpha: number;
  heat: number;
}

interface Props {
  graph: RepoGraph;
  label: string;
  selected?: string | null;
  onSelect?: (path: string | null) => void;
  /** Enter on the selected file. */
  onOpen?: (path: string) => void;
  /** Given (even empty) while the map shows a run: files are then coloured by what the run did with them. */
  marks?: ReadonlyMap<string, Mark>;
  /** Only this kind of file stays lit. */
  only?: FileKind | null;
  /** Files matching this text stay lit; the rest step back. */
  filter?: string;
  /** Pixels covered by an overlay on the right, kept clear when fitting. */
  insetRight?: number;
  /** Play the opening once: files travel from their folder's centre to their place. */
  intro?: boolean;
  className?: string;
}

/** All drawing state lives outside React: the canvas redraws at frame rate, React renders on real changes. */
class MapEngine {
  view = { x: 0, y: 0, k: 1 };
  target = { x: 0, y: 0, k: 1 };
  hover = -1;
  pointer: [number, number] | null = null; // on the canvas; files near it catch the light
  selected = -1;
  marks: ReadonlyMap<string, Mark> = NO_MARKS;
  filter = "";
  only: FileKind | null = null;
  run = false; // showing a run, not the repository
  inset = 0;
  private looks: Look[];
  private rings: { i: number; at: number }[] = [];
  private heat = 0;
  private frame = 0;
  private last = 0;
  private introAt = 0;
  private visible = true;
  private sized = false; // no camera move means anything before the canvas has a size
  private moved = false; // the user took the camera; stop refitting on resize
  private w = 1;
  private h = 1;
  private c: Record<string, RGB>;
  private maxUse: number;

  constructor(private canvas: HTMLCanvasElement, public layout: Layout, intro: boolean) {
    this.c = Object.fromEntries(["iron-950", "iron-900", "iron-850", "iron-800", "iron-700", "seam", "seam-strong", "ash-50", "ash-100", "ash-300", "ash-500", "steel", "forge", "forge-hot", "violet", "sea", ...FILE_KINDS.map((k) => `file-${k.kind}`)].map((n) => [n, token(n)]));
    this.maxUse = Math.max(1, ...layout.bodies.map((b) => b.usedBy));
    this.looks = layout.bodies.map((_, i) => this.goal(i));
    if (intro && !reducedMotion()) this.introAt = performance.now();
  }

  resize(w: number, h: number): void {
    this.w = w;
    this.h = h;
    const dpr = Math.min(2, window.devicePixelRatio || 1);
    this.canvas.width = Math.round(w * dpr);
    this.canvas.height = Math.round(h * dpr);
    this.canvas.getContext("2d")!.setTransform(dpr, 0, 0, dpr, 0, 0);
    if (!this.moved) this.fit(true);
    if (!this.sized) {
      this.sized = true;
      if (this.selected >= 0) this.reveal(this.selected);
    }
    this.draw(performance.now());
    this.wake();
  }

  setVisible(visible: boolean): void {
    this.visible = visible;
    if (visible) this.wake();
  }

  destroy(): void {
    cancelAnimationFrame(this.frame);
    this.visible = false;
  }

  setMarks(marks: ReadonlyMap<string, Mark>): void {
    const now = performance.now();
    for (const [path, mark] of marks) {
      const i = this.layout.index.get(path);
      if (i !== undefined && mark !== this.marks.get(path) && (mark === "hot" || mark === "cited")) this.rings.push({ i, at: now });
    }
    this.marks = marks;
    this.wake();
  }

  fit(now = false): void {
    let x0 = Infinity, y0 = Infinity, x1 = -Infinity, y1 = -Infinity;
    for (const b of this.layout.bodies) {
      x0 = Math.min(x0, b.x - b.r); y0 = Math.min(y0, b.y - b.r - 16);
      x1 = Math.max(x1, b.x + b.r); y1 = Math.max(y1, b.y + b.r);
    }
    if (!isFinite(x0)) return;
    const pad = 54; // a folder's outline reaches about this far past its files
    const top = 20; // the "Find a file" box sits over the top edge
    const bottom = this.w < 560 ? 40 : 24; // the key to the colours; on a phone it takes a line of its own
    const w = Math.max(80, this.w - this.inset);
    const k = Math.max(MIN_ZOOM, Math.min(2.3, (w - pad * 2) / Math.max(1, x1 - x0), (this.h - pad * 2 - top - bottom) / Math.max(1, y1 - y0)));
    this.target = { k, x: w / 2 - ((x0 + x1) / 2) * k, y: (this.h + top - bottom) / 2 - ((y0 + y1) / 2) * k };
    this.moved = false;
    if (now || reducedMotion()) this.view = { ...this.target };
    this.wake();
  }

  zoom(factor: number, px = (this.w - this.inset) / 2, py = this.h / 2): void {
    const k = Math.max(MIN_ZOOM, Math.min(MAX_ZOOM, this.target.k * factor));
    const f = k / this.target.k;
    this.target = { k, x: px - (px - this.target.x) * f, y: py - (py - this.target.y) * f };
    this.moved = true;
    if (reducedMotion()) this.view = { ...this.target };
    this.wake();
  }

  pan(dx: number, dy: number): void {
    this.target.x += dx; this.target.y += dy;
    this.view.x += dx; this.view.y += dy;
    this.moved = true;
    this.wake();
  }

  /** Bring a file into the open part of the map, moving only as far as needed. */
  reveal(i: number): void {
    if (!this.sized) return;
    const b = this.layout.bodies[i];
    const sx = b.x * this.target.k + this.target.x;
    const sy = b.y * this.target.k + this.target.y;
    const w = this.w - this.inset;
    if (sx < 70 || sx > w - 70 || sy < 60 || sy > this.h - 60) {
      this.target.x += w / 2 - sx;
      this.target.y += this.h / 2 - sy;
      this.moved = true;
      if (reducedMotion()) this.view = { ...this.target };
    }
    this.wake();
  }

  reheat(): void {
    this.heat = Math.max(this.heat, 0.45);
    this.wake();
  }

  world(px: number, py: number): [number, number] {
    return [(px - this.view.x) / this.view.k, (py - this.view.y) / this.view.k];
  }

  at(px: number, py: number): number {
    const [x, y] = this.world(px, py);
    let best = -1, near = Infinity;
    this.layout.bodies.forEach((b, i) => {
      const d = Math.hypot(b.x - x, b.y - y) - b.r;
      if (d < near) { near = d; best = i; }
    });
    return near * this.view.k < 7 ? best : -1;
  }

  /** The nearest file in a direction, for arrow keys. */
  towards(from: number, dx: number, dy: number): number {
    const a = this.layout.bodies[from];
    let best = -1, score = Infinity;
    this.layout.bodies.forEach((b, i) => {
      if (i === from) return;
      const along = (b.x - a.x) * dx + (b.y - a.y) * dy;
      const across = Math.abs((b.x - a.x) * dy) + Math.abs((b.y - a.y) * dx);
      if (along <= 4) return;
      const s = along + across * 2.2;
      if (s < score) { score = s; best = i; }
    });
    return best;
  }

  /** The file whose dependencies are being traced. A hovered file without any changes nothing around it. */
  private focused(): number {
    return this.hover >= 0 && this.layout.neighbours[this.hover].size ? this.hover : this.selected;
  }

  private matches(i: number): boolean {
    const b = this.layout.bodies[i];
    return (!this.only || b.kind === this.only) && (!this.filter || b.path.toLowerCase().includes(this.filter));
  }

  private get filtering(): boolean {
    return !!this.filter || !!this.only;
  }

  private goal(i: number): Look {
    const b = this.layout.bodies[i];
    const { c } = this;
    // The more files use it, the brighter it is: within its kind's colour, or in plain steel during a run.
    const use = Math.sqrt(b.usedBy / this.maxUse);
    let colour = this.run
      ? mix(c["iron-700"], c["ash-300"], b.usedBy ? 0.28 + use * 0.72 : b.code ? 0.16 : 0.04)
      : mix(mix(c["iron-850"], c[`file-${b.kind}`], b.usedBy ? 0.72 + use * 0.28 : b.code ? 0.62 : 0.56), c["ash-50"], use * 0.3);
    if (this.pointer) {
      const [px, py] = this.pointer;
      const away = Math.hypot(b.x * this.view.k + this.view.x - px, b.y * this.view.k + this.view.y - py);
      if (away < 150) colour = mix(colour, c["ash-50"], 0.5 * (1 - away / 150) ** 2);
    }
    let alpha = 1;
    let heat = 0;
    const mark = this.marks.get(b.path);
    if (mark === "hot") { colour = c.forge; heat = 1; }
    else if (mark === "read") colour = c.violet;
    else if (mark === "cited") { colour = c.sea; heat = 0.45; }
    else if (mark === "seen") colour = c["ash-500"];
    else if (this.marks.size) alpha = 0.38;
    const focus = this.focused();
    if (this.filtering) alpha = this.matches(i) ? 1 : 0.14;
    else if (focus >= 0 && focus !== i && !this.layout.neighbours[focus].has(i)) alpha = Math.min(alpha, mark ? 0.7 : 0.26);
    return { colour, alpha, heat };
  }

  wake(): void {
    if (!this.frame && this.visible) {
      this.last = performance.now();
      this.frame = requestAnimationFrame(this.tick);
    }
  }

  private tick = (now: number): void => {
    this.frame = 0;
    const dt = Math.min(50, now - this.last);
    this.last = now;
    const still = reducedMotion();
    let busy = false;
    if (this.heat > 0.02) {
      step(this.layout, this.heat);
      this.heat *= 0.965;
      busy = true;
    }
    const ease = still ? 1 : 1 - Math.exp(-dt / 85);
    for (const key of ["x", "y", "k"] as const) {
      const gap = this.target[key] - this.view[key];
      if (Math.abs(gap) > (key === "k" ? 0.0005 : 0.1)) { this.view[key] += gap * ease; busy = true; } else this.view[key] = this.target[key];
    }
    const settle = still ? 1 : 1 - Math.exp(-dt / 110);
    this.looks.forEach((look, i) => {
      const goal = this.goal(i);
      if (Math.abs(goal.alpha - look.alpha) > 0.01 || Math.abs(goal.heat - look.heat) > 0.01 || Math.abs(goal.colour[0] - look.colour[0]) + Math.abs(goal.colour[2] - look.colour[2]) > 1.5) {
        look.alpha += (goal.alpha - look.alpha) * settle;
        look.heat += (goal.heat - look.heat) * settle;
        look.colour = mix(look.colour, goal.colour, settle);
        busy = true;
      } else Object.assign(look, goal);
    });
    this.rings = still ? [] : this.rings.filter((r) => now - r.at < 900);
    if (this.rings.length || (this.introAt && now - this.introAt < 1300)) busy = true;
    // Dependencies flow only along the file in focus, and files being read keep breathing.
    if (!still && (this.focused() >= 0 || Array.from(this.marks.values()).includes("hot"))) busy = true;
    this.draw(now);
    if (busy && this.visible) this.frame = requestAnimationFrame(this.tick);
  };

  private draw(now: number): void {
    const ctx = this.canvas.getContext("2d");
    if (!ctx) return;
    const { bodies, springs, plates, neighbours } = this.layout;
    const { c, view } = this;
    ctx.clearRect(0, 0, this.w, this.h);
    ctx.save();
    ctx.translate(view.x, view.y);
    ctx.scale(view.k, view.k);

    // Opening: each file leaves its folder's centre in turn and settles with a long ease-out.
    const intro = this.introAt ? now - this.introAt : Infinity;
    if (intro > 1300) this.introAt = 0;
    const centres = plates.map((p) => {
      let x = 0, y = 0;
      for (const m of p.members) { x += bodies[m].x; y += bodies[m].y; }
      return [x / p.members.length, y / p.members.length] as [number, number];
    });
    const placed = bodies.map((b, i) => {
      if (intro > 1300) return [b.x, b.y, 1] as const;
      const t = Math.max(0, Math.min(1, (intro - (i / bodies.length) * 500) / 750));
      const e = 1 - Math.pow(1 - t, 4);
      const [gx, gy] = centres[b.group];
      return [gx + (b.x - gx) * e, gy + (b.y - gy) * e, e] as const;
    });
    const opened = intro > 1300 ? 1 : Math.max(0, Math.min(1, (intro - 350) / 800));

    const focus = this.focused();
    ctx.lineJoin = "round";
    ctx.lineCap = "round";
    plates.forEach((p) => {
      const pts = hull(p.members.map((m) => [placed[m][0], placed[m][1]] as [number, number]));
      const n = pts.length;
      ctx.beginPath();
      if (n < 3) {
        ctx.moveTo(pts[0][0], pts[0][1]);
        ctx.lineTo(pts[n - 1][0] + 0.01, pts[n - 1][1]);
      } else {
        // A smooth closed curve through the middle of each side, so a plate has no corners.
        const middle = (i: number): [number, number] => [(pts[i % n][0] + pts[(i + 1) % n][0]) / 2, (pts[i % n][1] + pts[(i + 1) % n][1]) / 2];
        ctx.moveTo(...middle(0));
        for (let i = 1; i <= n; i++) ctx.quadraticCurveTo(pts[i % n][0], pts[i % n][1], ...middle(i));
      }
      ctx.closePath();
      // A folder takes a breath of the colour most of its files have.
      const tint = c[`file-${p.kind}`];
      ctx.strokeStyle = rgba(this.run ? c.seam : mix(c.seam, tint, 0.3));
      ctx.lineWidth = 60;
      ctx.stroke();
      ctx.strokeStyle = ctx.fillStyle = rgba(this.run ? c["iron-850"] : mix(c["iron-850"], tint, 0.07));
      ctx.lineWidth = 60 - 2 / view.k;
      ctx.stroke();
      ctx.fill();
    });

    ctx.lineWidth = 1 / view.k;
    springs.forEach((s) => {
      const near = focus >= 0 && (s.source === focus || s.target === focus);
      const [ax, ay] = placed[s.source];
      const [bx, by] = placed[s.target];
      const la = this.looks[s.source], lb = this.looks[s.target];
      const lit = this.marks.size > 0 && this.marks.has(bodies[s.source].path) && this.marks.has(bodies[s.target].path);
      const alpha = (near ? 0.75 : lit ? 0.55 : focus >= 0 || this.filtering ? 0.16 : 0.5) * Math.max(0.3, Math.min(la.alpha, lb.alpha)) * opened;
      // A dependency is drawn in the colour of the file that depends, so it shows who leans on what.
      const from = c[`file-${bodies[s.source].kind}`];
      ctx.strokeStyle = rgba(this.run ? (near || lit ? c.steel : c["seam-strong"]) : near ? from : mix(c["seam-strong"], from, 0.4), alpha);
      ctx.beginPath();
      ctx.moveTo(ax, ay);
      ctx.lineTo(bx, by);
      ctx.stroke();
      if (near && !reducedMotion()) {
        // A bead runs from the file that depends to the file it depends on.
        const phase = (now / 1300 + (s.source * 0.37 + s.target * 0.61)) % 1;
        ctx.fillStyle = rgba(c["ash-50"], 0.9 * Math.sin(phase * Math.PI));
        ctx.beginPath();
        ctx.arc(ax + (bx - ax) * phase, ay + (by - ay) * phase, 1.9 / Math.sqrt(view.k), 0, Math.PI * 2);
        ctx.fill();
      }
    });

    for (const ring of this.rings) {
      const t = (now - ring.at) / 900;
      const b = bodies[ring.i];
      const cited = this.marks.get(b.path) === "cited";
      ctx.strokeStyle = rgba(cited ? c.sea : c["forge-hot"], (1 - t) * 0.8);
      ctx.lineWidth = 2 / view.k;
      ctx.beginPath();
      const reach = b.r + 34 * (1 - Math.pow(1 - t, 3));
      ctx.roundRect(b.x - reach, b.y - reach, reach * 2, reach * 2, reach * 0.35);
      ctx.stroke();
    }

    bodies.forEach((b, i) => {
      const [x, y, scale] = placed[i];
      const look = this.looks[i];
      const breathe = look.heat > 0.6 && !reducedMotion() ? 1 + Math.sin(now / 170) * 0.09 : 1;
      const r = b.r * scale * breathe * (i === this.hover ? 1.18 : 1);
      if (look.heat > 0.05) {
        const g = ctx.createRadialGradient(x, y, r * 0.5, x, y, r * 3.4);
        g.addColorStop(0, rgba(look.colour, 0.34 * look.heat));
        g.addColorStop(1, rgba(look.colour, 0));
        ctx.fillStyle = g;
        ctx.fillRect(x - r * 3.4, y - r * 3.4, r * 6.8, r * 6.8);
      }
      ctx.globalAlpha = look.alpha;
      ctx.beginPath();
      ctx.roundRect(x - r, y - r, r * 2, r * 2, Math.min(4, r * 0.4));
      // Opaque base first so lines never show through a file that has stepped back.
      ctx.fillStyle = rgba(c["iron-850"]);
      ctx.globalAlpha = 1;
      ctx.fill();
      ctx.globalAlpha = look.alpha;
      ctx.fillStyle = rgba(look.colour);
      ctx.fill();
      if (r * view.k > 6) {
        // Light along the top edge: these are bars of metal, not flat squares.
        ctx.strokeStyle = rgba(c["ash-50"], 0.28);
        ctx.lineWidth = 1 / view.k;
        ctx.beginPath();
        ctx.moveTo(x - r + 3 / view.k, y - r + 0.7 / view.k);
        ctx.lineTo(x + r - 3 / view.k, y - r + 0.7 / view.k);
        ctx.stroke();
      }
      if (i === this.selected || i === this.hover) {
        ctx.globalAlpha = 1;
        ctx.strokeStyle = rgba(i === this.selected ? c["ash-50"] : c.steel);
        ctx.lineWidth = 2 / view.k;
        ctx.beginPath();
        ctx.roundRect(x - r - 2 / view.k, y - r - 2 / view.k, r * 2 + 4 / view.k, r * 2 + 4 / view.k, Math.min(5, r * 0.45));
        ctx.stroke();
      }
      ctx.globalAlpha = 1;
    });
    ctx.restore();

    this.drawLabels(ctx, focus, centres, neighbours, opened);
  }

  /** Text is drawn in screen space at a constant size; anything that would collide is left out. */
  private drawLabels(ctx: CanvasRenderingContext2D, focus: number, centres: [number, number][], neighbours: Set<number>[], opened: number): void {
    const { bodies, plates } = this.layout;
    const { c, view } = this;
    // Files count as taken space too: a name never sits on top of a neighbour.
    const taken = bodies.map((b): [number, number, number, number] => {
      const x = b.x * view.k + view.x, y = b.y * view.k + view.y, r = b.r * view.k;
      return [x - r, y - r, x + r, y + r];
    });
    /** Tries each position in turn; the last resort for a label that must show is the first one. */
    const put = (text: string, spots: [number, number][], colour: RGB, alpha: number, must: boolean): void => {
      const w = ctx.measureText(text).width;
      const boxAt = ([sx, sy]: [number, number]): [number, number, number, number] => [sx - w / 2 - 3, sy - 9, sx + w / 2 + 3, sy + 5];
      const spot = spots.find((s) => {
        const b = boxAt(s);
        return !taken.some((t) => b[0] < t[2] && b[2] > t[0] && b[1] < t[3] && b[3] > t[1]);
      }) ?? (must ? spots[0] : null);
      if (!spot) return;
      const [x, y] = spot;
      taken.push(boxAt(spot));
      ctx.lineWidth = 3.5;
      ctx.lineJoin = "round";
      ctx.strokeStyle = rgba(c["iron-900"], 0.92 * alpha);
      ctx.strokeText(text, x, y);
      ctx.fillStyle = rgba(colour, alpha);
      ctx.fillText(text, x, y);
    };
    ctx.textAlign = "center";
    const style = getComputedStyle(document.documentElement);
    ctx.font = `600 11px ${style.getPropertyValue("--font-sans")}`;
    plates.forEach((p, g) => {
      let top = Infinity;
      for (const m of p.members) top = Math.min(top, bodies[m].y - bodies[m].r);
      const sx = centres[g][0] * view.k + view.x;
      const sy = (top - 15) * view.k + view.y;
      put(p.label, [[sx, Math.round(sy)]], c["ash-300"], (focus >= 0 || this.filtering ? 0.6 : 1) * opened, false);
    });
    ctx.font = `11px ${style.getPropertyValue("--font-mono")}`;
    const rank = bodies
      .map((b, i) => {
        const mark = this.marks.get(b.path);
        let score = b.usedBy * view.k;
        if (i === this.hover) score = 1e6;
        else if (i === this.selected) score = 1e5;
        else if (mark === "hot" || mark === "cited") score = 1e4 + b.usedBy;
        else if (focus >= 0) score = neighbours[focus].has(i) ? 1e3 + b.usedBy : -1;
        else if (this.filtering) score = this.matches(i) ? 500 + b.usedBy : -1;
        else if (this.marks.size) score = mark ? 300 : -1;
        return { i, score };
      })
      .filter((e) => e.score >= (view.k > 1.5 ? 0 : view.k > 0.85 ? 3 : 5))
      .sort((a, b) => b.score - a.score)
      .slice(0, 40);
    for (const { i, score } of rank) {
      const b = bodies[i];
      const strong = score >= 1e4;
      const x = b.x * view.k + view.x;
      const y = b.y * view.k + view.y;
      const r = b.r * view.k;
      const half = ctx.measureText(b.name).width / 2;
      put(b.name, [[x, y + r + 14], [x, y - r - 7], [x + r + half + 6, y + 4], [x - r - half - 6, y + 4]], strong ? c["ash-50"] : c["ash-300"], opened, score >= 1e5);
    }
  }
}

export function CodeMap({ graph, label, selected = null, onSelect, onOpen, marks, only = null, filter = "", insetRight = 0, intro = false, className }: Props) {
  const box = useRef<HTMLDivElement>(null);
  const canvas = useRef<HTMLCanvasElement>(null);
  const engine = useRef<MapEngine | null>(null);
  const drag = useRef<{ id: number; body: number; x: number; y: number; far: boolean } | null>(null);
  const [cursor, setCursor] = useState("grab");
  const layout = useMemo(() => createLayout(graph), [graph]);

  useEffect(() => {
    const el = canvas.current!;
    const map = new MapEngine(el, layout, intro);
    engine.current = map;
    const size = new ResizeObserver(([entry]) => map.resize(entry.contentRect.width, entry.contentRect.height));
    size.observe(box.current!);
    const seen = new IntersectionObserver(([entry]) => map.setVisible(entry.isIntersecting));
    seen.observe(el);
    // Plain scrolling still scrolls the page; Ctrl+scroll and trackpad pinch zoom the map.
    const onWheel = (e: WheelEvent) => {
      if (!e.ctrlKey && !e.metaKey) return;
      e.preventDefault();
      const rect = el.getBoundingClientRect();
      map.zoom(Math.exp(-e.deltaY * 0.0022), e.clientX - rect.left, e.clientY - rect.top);
    };
    el.addEventListener("wheel", onWheel, { passive: false });
    return () => {
      el.removeEventListener("wheel", onWheel);
      size.disconnect();
      seen.disconnect();
      map.destroy();
      engine.current = null;
    };
    // `intro` only matters when the map is created.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [layout]);

  useEffect(() => {
    const map = engine.current;
    if (!map) return;
    map.inset = insetRight;
    map.fit(true);
  }, [insetRight, layout]);
  useEffect(() => {
    const map = engine.current;
    if (!map) return;
    map.selected = selected ? layout.index.get(selected) ?? -1 : -1;
    if (map.selected >= 0) map.reveal(map.selected);
    map.wake();
  }, [selected, layout]);
  useEffect(() => {
    if (!engine.current) return;
    engine.current.run = !!marks;
    engine.current.setMarks(marks ?? NO_MARKS);
  }, [marks, layout]);
  useEffect(() => {
    const map = engine.current;
    if (!map) return;
    map.filter = filter.trim().toLowerCase();
    map.only = only;
    map.wake();
  }, [filter, only, layout]);

  const point = (e: PointerEvent<HTMLCanvasElement>): [number, number] => {
    const rect = e.currentTarget.getBoundingClientRect();
    return [e.clientX - rect.left, e.clientY - rect.top];
  };
  const onDown = (e: PointerEvent<HTMLCanvasElement>) => {
    if (e.button !== 0 || !engine.current) return;
    const [x, y] = point(e);
    drag.current = { id: e.pointerId, body: engine.current.at(x, y), x, y, far: false };
    e.currentTarget.setPointerCapture(e.pointerId);
  };
  const onMove = (e: PointerEvent<HTMLCanvasElement>) => {
    const map = engine.current;
    if (!map) return;
    const [x, y] = point(e);
    const d = drag.current;
    if (!d) {
      const hit = map.at(x, y);
      if (hit !== map.hover) setCursor(hit >= 0 ? "pointer" : "grab");
      map.hover = hit;
      map.pointer = [x, y];
      map.wake();
      return;
    }
    if (!d.far && Math.hypot(x - d.x, y - d.y) < 4) return;
    d.far = true;
    setCursor("grabbing");
    if (d.body >= 0) {
      const b = layout.bodies[d.body];
      [b.x, b.y] = map.world(x, y);
      b.pinned = true;
      map.reheat();
    } else {
      map.pan(x - d.x, y - d.y);
      d.x = x; d.y = y;
    }
  };
  const onUp = () => {
    const d = drag.current;
    drag.current = null;
    if (!d) return;
    if (d.body >= 0) layout.bodies[d.body].pinned = false;
    setCursor(d.body >= 0 ? "pointer" : "grab");
    if (!d.far) onSelect?.(d.body >= 0 ? layout.bodies[d.body].path : null);
  };
  const onLeave = () => {
    if (!engine.current || drag.current) return;
    engine.current.hover = -1;
    engine.current.pointer = null;
    engine.current.wake();
  };
  const onKey = (e: KeyboardEvent<HTMLCanvasElement>) => {
    const map = engine.current;
    if (!map || e.ctrlKey || e.metaKey || e.altKey) return;
    const arrows: Record<string, [number, number]> = { ArrowLeft: [-1, 0], ArrowRight: [1, 0], ArrowUp: [0, -1], ArrowDown: [0, 1] };
    if (e.key in arrows && onSelect) {
      const from = map.selected >= 0 ? map.selected : -1;
      const next = from < 0 ? layout.bodies.reduce((best, b, i) => (b.usedBy > layout.bodies[best].usedBy ? i : best), 0) : map.towards(from, ...arrows[e.key]);
      if (next >= 0) onSelect(layout.bodies[next].path);
    } else if (e.key === "Enter" && map.selected >= 0) onOpen?.(layout.bodies[map.selected].path);
    else if (e.key === "Escape" && map.selected >= 0) onSelect?.(null);
    else if (e.key === "+" || e.key === "=") map.zoom(1.3);
    else if (e.key === "-") map.zoom(1 / 1.3);
    else if (e.key === "0") map.fit();
    else return;
    e.preventDefault();
  };

  const control = "grid size-7 place-items-center text-ash-300 transition-colors duration-150 hover:bg-iron-750 hover:text-ash-50 active:bg-iron-700";
  return (
    <div ref={box} className={cx("relative overflow-hidden", className)}>
      <canvas
        ref={canvas}
        tabIndex={0}
        role="application"
        aria-label={`${label}. ${graph.nodes.length} files, ${graph.edges.length} dependencies.${onSelect ? " Arrow keys move between files, Enter opens the selected file, plus and minus zoom, 0 fits the map." : " Plus and minus zoom, 0 fits the map."}`}
        className="absolute inset-0 size-full touch-pan-y -outline-offset-2"
        style={{ cursor }}
        onPointerDown={onDown}
        onPointerMove={onMove}
        onPointerUp={onUp}
        onPointerCancel={onUp}
        onPointerLeave={onLeave}
        onKeyDown={onKey}
      />
      <p aria-live="polite" className="sr-only">{selected ? `Selected ${selected}` : ""}</p>
      <div className="absolute bottom-3 left-3 flex divide-x divide-seam overflow-hidden rounded-md border border-seam-strong bg-iron-800">
        <button type="button" className={control} aria-label="Zoom in" title="Zoom in (Ctrl + scroll)" onClick={() => engine.current?.zoom(1.35)}><Plus className="size-3.5" aria-hidden /></button>
        <button type="button" className={control} aria-label="Zoom out" title="Zoom out (Ctrl + scroll)" onClick={() => engine.current?.zoom(1 / 1.35)}><Minus className="size-3.5" aria-hidden /></button>
        <button type="button" className={control} aria-label="Fit the whole map" title="Fit the whole map" onClick={() => engine.current?.fit()}><Scan className="size-3.5" aria-hidden /></button>
      </div>
    </div>
  );
}
