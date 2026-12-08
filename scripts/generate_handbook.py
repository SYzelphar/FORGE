"""Generate docs/FORGE_Engineering_Handbook.pdf from the Markdown documentation (ADR-017).

Sources: docs/handbook/NN-*.md in order. Directives inside them:
    <!-- include:../DECISIONS.md -->   inline another Markdown file (its H1 title is dropped)
    <!-- diagram:system -->            vector diagram drawn below (system, workflow)
    <!-- chart:retrieval -->           bar chart built from docs/eval/retrieval_results_requests_code_first.json
Re-run after editing any source:
    backend\\.venv\\Scripts\\python.exe scripts\\generate_handbook.py
"""

from __future__ import annotations

import datetime as dt
import json
import re
import sys
import textwrap
from pathlib import Path

from markdown_it import MarkdownIt
from reportlab.graphics.charts.barcharts import VerticalBarChart
from reportlab.graphics.charts.legends import Legend
from reportlab.graphics.shapes import Drawing, Line, Polygon, Rect, String
from reportlab.lib import colors
from reportlab.lib.enums import TA_LEFT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import (
    BaseDocTemplate,
    Frame,
    ListFlowable,
    ListItem,
    NextPageTemplate,
    PageBreak,
    PageTemplate,
    Paragraph,
    Spacer,
    Table,
    TableStyle,
    XPreformatted,
)
from reportlab.platypus.tableofcontents import TableOfContents

ROOT = Path(__file__).resolve().parents[1]
DOCS = ROOT / "docs"
HANDBOOK_DIR = DOCS / "handbook"
OUTPUT = DOCS / "FORGE_Engineering_Handbook.pdf"

INK = colors.HexColor("#14181f")
MUTED = colors.HexColor("#5a6474")
ACCENT = colors.HexColor("#2c518b")
RULE = colors.HexColor("#c9d2de")
CODE_BG = colors.HexColor("#f2f4f8")
HEAD_BG = colors.HexColor("#e6ecf5")
TEMPER = ["#ff7a2f", "#d4b35f", "#c58f58", "#a088db", "#6399e8"]

# --- fonts: prefer system fonts with wide Unicode coverage, fall back to ReportLab's bundled Vera --------

FONT_CANDIDATES = [
    ("Body", {"normal": "segoeui.ttf", "bold": "segoeuib.ttf", "italic": "segoeuii.ttf", "boldItalic": "segoeuiz.ttf"}),
    ("Body", {"normal": "DejaVuSans.ttf", "bold": "DejaVuSans-Bold.ttf", "italic": "DejaVuSans-Oblique.ttf", "boldItalic": "DejaVuSans-BoldOblique.ttf"}),
]
MONO_CANDIDATES = [{"normal": "consola.ttf", "bold": "consolab.ttf"}, {"normal": "DejaVuSansMono.ttf", "bold": "DejaVuSansMono-Bold.ttf"}]
FONT_DIRS = [Path("C:/Windows/Fonts"), Path("/usr/share/fonts/truetype/dejavu"), Path("/Library/Fonts"), Path("/System/Library/Fonts")]

FALLBACK_CHARS = {
    "→": "->", "←": "<-", "↔": "<->", "≈": "~", "Σ": "Sum", "‖": "||", "≥": ">=", "≤": "<=", "≠": "!=",
    "₁": "1", "ₙ": "n", "ᵢ": "i", "…": "...", "—": "-", "–": "-", "·": ".", "×": "x", "±": "+/-",
    "─": "-", "┬": "+", "┐": "+", "┘": "+", "▲": "^", "▼": "v", "▶": ">", "◀": "<", "│": "|", "└": "+",
}
_cmaps: dict[str, set[int]] = {}


def _find(name: str) -> Path | None:
    for directory in FONT_DIRS:
        path = directory / name
        if path.is_file():
            return path
    return None


def register_fonts() -> tuple[str, str, str]:
    body = mono = None
    for family, files in FONT_CANDIDATES:
        paths = {k: _find(v) for k, v in files.items()}
        if all(paths.values()):
            for style, path in paths.items():
                name = f"{family}-{style}"
                pdfmetrics.registerFont(TTFont(name, str(path)))
                _cmaps[name] = set(pdfmetrics.getFont(name).face.charToGlyph)
            pdfmetrics.registerFontFamily(family, normal=f"{family}-normal", bold=f"{family}-bold",
                                          italic=f"{family}-italic", boldItalic=f"{family}-boldItalic")
            body = family
            break
    for files in MONO_CANDIDATES:
        paths = {k: _find(v) for k, v in files.items()}
        if all(paths.values()):
            for style, path in paths.items():
                name = f"Mono-{style}"
                pdfmetrics.registerFont(TTFont(name, str(path)))
                _cmaps[name] = set(pdfmetrics.getFont(name).face.charToGlyph)
            pdfmetrics.registerFontFamily("Mono", normal="Mono-normal", bold="Mono-bold", italic="Mono-normal", boldItalic="Mono-bold")
            mono = "Mono-normal"
            break
    if body is None:  # ReportLab ships Bitstream Vera
        import reportlab

        vera = Path(reportlab.__file__).parent / "fonts"
        for style, file in {"normal": "Vera.ttf", "bold": "VeraBd.ttf", "italic": "VeraIt.ttf", "boldItalic": "VeraBI.ttf"}.items():
            pdfmetrics.registerFont(TTFont(f"Body-{style}", str(vera / file)))
            _cmaps[f"Body-{style}"] = set(pdfmetrics.getFont(f"Body-{style}").face.charToGlyph)
        pdfmetrics.registerFontFamily("Body", normal="Body-normal", bold="Body-bold", italic="Body-italic", boldItalic="Body-boldItalic")
        body = "Body"
    return f"{body}-normal", f"{body}-bold", mono or "Courier"


def safe(text: str, font: str) -> str:
    """Replace characters the font cannot draw with ASCII equivalents (no silent tofu boxes)."""
    cmap = _cmaps.get(font)
    if cmap is None:  # standard Type-1 font: Latin-1 only
        return "".join(FALLBACK_CHARS.get(ch, ch) if ord(ch) > 255 else ch for ch in text)
    # Control characters (newlines in code blocks!) are layout, not glyphs: always keep them.
    return "".join(ch if ord(ch) < 32 or ord(ch) in cmap else FALLBACK_CHARS.get(ch, "?") for ch in text)


def esc(text: str) -> str:
    return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


# --- styles ---------------------------------------------------------------------------------------

BODY, BOLD, MONO = register_fonts()
S = {
    "body": ParagraphStyle("body", fontName=BODY, fontSize=9.6, leading=13.6, textColor=INK, spaceAfter=5),
    "h1": ParagraphStyle("h1", fontName=BOLD, fontSize=21, leading=26, textColor=INK, spaceBefore=4, spaceAfter=12),
    "h2": ParagraphStyle("h2", fontName=BOLD, fontSize=13.2, leading=17, textColor=ACCENT, spaceBefore=12, spaceAfter=5),
    "h3": ParagraphStyle("h3", fontName=BOLD, fontSize=10.8, leading=14, textColor=INK, spaceBefore=9, spaceAfter=3),
    "h4": ParagraphStyle("h4", fontName=BOLD, fontSize=9.8, leading=13, textColor=INK, spaceBefore=6, spaceAfter=2),
    "cell": ParagraphStyle("cell", fontName=BODY, fontSize=7.9, leading=10.2, textColor=INK),
    "cellhead": ParagraphStyle("cellhead", fontName=BOLD, fontSize=7.9, leading=10.2, textColor=INK),
    "code": ParagraphStyle("code", fontName=MONO, fontSize=7.4, leading=9.6, textColor=INK, backColor=CODE_BG,
                           borderPadding=(5, 6, 5, 6), spaceBefore=4, spaceAfter=9, leftIndent=6, rightIndent=6),
    "quote": ParagraphStyle("quote", fontName=BODY, fontSize=9.4, leading=13.4, textColor=colors.HexColor("#2f3946"),
                            leftIndent=12, borderPadding=(2, 0, 2, 8), spaceAfter=6),
    "caption": ParagraphStyle("caption", fontName=BODY, fontSize=8, leading=10.5, textColor=MUTED, spaceAfter=10, alignment=TA_LEFT),
    "toc0": ParagraphStyle("toc0", fontName=BOLD, fontSize=10.5, leading=15, leftIndent=0, spaceBefore=4),
    "toc1": ParagraphStyle("toc1", fontName=BODY, fontSize=8.6, leading=11.5, leftIndent=14, textColor=MUTED),
}
CODE_WRAP = 102


# --- inline rendering -------------------------------------------------------------------------------


def inline(token, font: str = BODY) -> str:
    out: list[str] = []
    for child in token.children or []:
        kind = child.type
        if kind == "text":
            out.append(esc(safe(child.content, font)))
        elif kind == "code_inline":
            out.append(f'<font face="{MONO}" size="8.6" color="#24467a">{esc(safe(child.content, MONO))}</font>')
        elif kind == "strong_open":
            out.append("<b>")
        elif kind == "strong_close":
            out.append("</b>")
        elif kind == "em_open":
            out.append("<i>")
        elif kind == "em_close":
            out.append("</i>")
        elif kind == "link_open":
            out.append(f'<link href="{esc(child.attrs.get("href", ""))}" color="#2c518b">')
        elif kind == "link_close":
            out.append("</link>")
        elif kind == "softbreak":
            out.append(" ")
        elif kind == "hardbreak":
            out.append("<br/>")
        elif kind == "image":
            out.append(esc(child.content))
    return "".join(out)


def plain(markup: str) -> str:
    return re.sub(r"<[^>]+>", "", markup).replace("&lt;", "<").replace("&gt;", ">").replace("&amp;", "&")


# --- diagrams -------------------------------------------------------------------------------------


def _box(d: Drawing, x: float, y: float, w: float, h: float, label: str, sub: str = "", fill: str = "#eef2f8", stroke: str = "#2c518b") -> None:
    d.add(Rect(x, y, w, h, rx=4, ry=4, fillColor=colors.HexColor(fill), strokeColor=colors.HexColor(stroke), strokeWidth=0.8))
    d.add(String(x + w / 2, y + h / 2 + (3 if sub else -3), safe(label, BOLD), fontName=BOLD, fontSize=8, textAnchor="middle", fillColor=INK))
    if sub:
        d.add(String(x + w / 2, y + h / 2 - 8, safe(sub, BODY), fontName=BODY, fontSize=6.4, textAnchor="middle", fillColor=MUTED))


def _arrow(d: Drawing, x1: float, y1: float, x2: float, y2: float, color: str = "#5a6474", dash: list[int] | None = None) -> None:
    d.add(Line(x1, y1, x2, y2, strokeColor=colors.HexColor(color), strokeWidth=0.9, strokeDashArray=dash))
    import math

    angle = math.atan2(y2 - y1, x2 - x1)
    size = 4.5
    left = (x2 - size * math.cos(angle - 0.4), y2 - size * math.sin(angle - 0.4))
    right = (x2 - size * math.cos(angle + 0.4), y2 - size * math.sin(angle + 0.4))
    d.add(Polygon([x2, y2, left[0], left[1], right[0], right[1]], fillColor=colors.HexColor(color), strokeColor=colors.HexColor(color)))


def diagram_system(width: float) -> list:
    d = Drawing(width, 300)
    w = width
    _box(d, 10, 255, 150, 34, "React SPA", "frontend/src · Vite + Tailwind")
    _box(d, w - 160, 255, 150, 34, "Gemini API", "google-genai · structured JSON", fill="#fff5ec", stroke="#c5763a")
    _box(d, 190, 255, w - 380, 34, "FastAPI routes", "api/routes.py · schemas · error envelope")
    _arrow(d, 160, 272, 190, 272)
    _box(d, 190, 205, w - 380, 34, "Services", "repository · investigation · execution · jobs (thread pools)")
    _arrow(d, w / 2, 255, w / 2, 239)
    modules = [("ingestion", "zip · git · filter"), ("parsing", "tree-sitter · chunks"), ("retrieval", "FAISS · BM25 · RRF · rerank"),
               ("agents", "LangGraph · verify"), ("tools", "allowlist · validate"), ("llm", "client · prompts"), ("execution", "docker · junit")]
    mw = (w - 20 - 6 * 6) / 7
    for i, (name, sub) in enumerate(modules):
        x = 10 + i * (mw + 6)
        _box(d, x, 130, mw, 40, name, sub, fill="#f4f6fa")
        _arrow(d, w / 2, 205, x + mw / 2, 170, color="#9aa5b5")
    _arrow(d, w - 85, 255, w - 85 - 0.01, 175, color="#c5763a", dash=[2, 2])
    d.add(String(w - 80, 215, "LLM calls (planner, drafter, judge)", fontName=BODY, fontSize=6.2, fillColor=colors.HexColor("#c5763a")))
    stores = [("SQLite forge.db", "repos · files · symbols · chunks · imports · calls · investigations · events · tests"),
              ("Index files", "vectors.faiss · bm25.json · chunk_ids.json"),
              ("Snapshots + sandbox", "repositories/<id>/src · sandbox/<id>")]
    sw = (w - 40) / 3
    for i, (name, sub) in enumerate(stores):
        x = 10 + i * (sw + 10)
        _box(d, x, 40, sw, 40, name, sub[:70], fill="#f7f7f2", stroke="#7d8a9c")
        _arrow(d, x + sw / 2, 130, x + sw / 2, 80, color="#9aa5b5")
    _box(d, 10, 2, 170, 26, "bge-small / bge-reranker", "Hugging Face, local CPU", fill="#f4f6fa", stroke="#7d8a9c")
    _box(d, w - 180, 2, 170, 26, "Docker (optional)", "--network none sandbox", fill="#f4f6fa", stroke="#7d8a9c")
    return [d, Paragraph("Figure 2.1 — Components and data stores. Solid arrows: calls inside the process; dashed: external API.", S["caption"])]


def diagram_workflow(width: float) -> list:
    d = Drawing(width, 150)
    names = [("intake", "deterministic"), ("planner", "LLM: PlanOutput"), ("researcher", "tools, no LLM"),
             ("drafter", "LLM: task schema"), ("verifier", "checks + LLM judge"), ("finalizer", "deterministic")]
    bw, gap = (width - 20 - 5 * 14) / 6, 14
    xs = [10 + i * (bw + gap) for i in range(6)]
    for i, (name, sub) in enumerate(names):
        fill = "#fff5ec" if sub.startswith("LLM") or "judge" in sub else "#eef2f8"
        _box(d, xs[i], 60, bw, 36, name, sub, fill=fill)
        if i:
            _arrow(d, xs[i - 1] + bw, 78, xs[i], 78)
    # bounded loop: verifier -> researcher (drawn with right angles above the line)
    loop = colors.HexColor("#8a6fc4")
    y = 120
    d.add(Line(xs[4] + bw / 2, 96, xs[4] + bw / 2, y, strokeColor=loop, strokeWidth=0.9))
    d.add(Line(xs[4] + bw / 2, y, xs[2] + bw / 2, y, strokeColor=loop, strokeWidth=0.9))
    _arrow(d, xs[2] + bw / 2, y, xs[2] + bw / 2, 96, color="#8a6fc4")
    d.add(String((xs[2] + xs[4]) / 2 + bw / 2, y + 5, "needs_more_research  (rounds left AND a new follow-up call)", fontName=BODY, fontSize=6.6,
                 textAnchor="middle", fillColor=loop))
    # error path
    d.add(Line(xs[1] + bw / 2, 60, xs[1] + bw / 2, 30, strokeColor=colors.HexColor("#d05a4f"), strokeWidth=0.8, strokeDashArray=[2, 2]))
    d.add(Line(xs[1] + bw / 2, 30, xs[5] + bw / 2, 30, strokeColor=colors.HexColor("#d05a4f"), strokeWidth=0.8, strokeDashArray=[2, 2]))
    _arrow(d, xs[5] + bw / 2, 30, xs[5] + bw / 2, 60, color="#d05a4f", dash=[2, 2])
    d.add(String(width / 2, 18, "any node sets state['error']  ->  finalizer  (recursion_limit = 30)", fontName=BODY, fontSize=6.6,
                 textAnchor="middle", fillColor=colors.HexColor("#d05a4f")))
    return [d, Paragraph("Figure 2.2 — The investigation StateGraph (agents/graph.py). Orange: LLM steps. Violet: the bounded re-investigation edge.", S["caption"])]


def chart_retrieval(width: float) -> list:
    path = DOCS / "eval" / "retrieval_results_requests_code_first.json"  # current defaults (ADR-024)
    if not path.is_file():
        return [Paragraph("(Retrieval results not found — run scripts/evaluate_retrieval.py --tag requests_code_first.)", S["caption"])]
    results = json.loads(path.read_text(encoding="utf-8"))
    modes = [m["mode"] for m in results["modes"]]
    categories = sorted(results["modes"][0]["by_category"])
    data = [[m["by_category"][c]["mrr@10"] for c in categories] + [m["overall"]["mrr@10"]] for m in results["modes"]]
    d = Drawing(width, 190)
    chart = VerticalBarChart()
    chart.x, chart.y, chart.width, chart.height = 40, 30, width - 170, 145
    chart.data = data
    chart.valueAxis.valueMin, chart.valueAxis.valueMax, chart.valueAxis.valueStep = 0, 1, 0.2
    chart.valueAxis.labels.fontName = BODY
    chart.valueAxis.labels.fontSize = 7
    chart.categoryAxis.categoryNames = [c.replace("_", " ") for c in categories] + ["overall"]
    chart.categoryAxis.labels.fontName = BODY
    chart.categoryAxis.labels.fontSize = 7.5
    chart.barSpacing, chart.groupSpacing = 1, 10
    for i, color in enumerate(TEMPER[: len(modes)]):
        chart.bars[i].fillColor = colors.HexColor(color)
        chart.bars[i].strokeColor = None
    d.add(chart)
    legend = Legend()
    legend.x, legend.y = width - 120, 160
    legend.fontName, legend.fontSize = BODY, 7.5
    legend.colorNamePairs = [(colors.HexColor(TEMPER[i]), modes[i].replace("_", " + ")) for i in range(len(modes))]
    legend.alignment = "right"
    d.add(legend)
    d.add(String(40, 180, "MRR@10 by question type (higher is better)", fontName=BOLD, fontSize=8, fillColor=INK))
    return [d, Paragraph(f"Figure 10.1 — Generated from docs/eval/retrieval_results_requests_code_first.json "
                         f"({results['generated_at'][:10]}, {results['questions']} questions, current defaults).", S["caption"])]


# --- block rendering ------------------------------------------------------------------------------

md = MarkdownIt("commonmark", {"html": True}).enable("table")


def _close_index(tokens: list, i: int) -> int:
    open_token = tokens[i]
    close_type = open_token.type.replace("_open", "_close")
    for j in range(i + 1, len(tokens)):
        if tokens[j].type == close_type and tokens[j].level == open_token.level:
            return j
    raise ValueError(f"unclosed {open_token.type}")


def render_table(tokens: list) -> Table:
    rows: list[list[str]] = []
    header_rows = 0
    current: list[str] | None = None
    in_head = False
    for token in tokens:
        if token.type == "thead_open":
            in_head = True
        elif token.type == "thead_close":
            in_head = False
        elif token.type == "tr_open":
            current = []
        elif token.type == "tr_close":
            rows.append(current or [])
            header_rows += 1 if in_head else 0
        elif token.type == "inline" and current is not None:
            current.append(inline(token))
    columns = max(len(r) for r in rows)
    lengths = [max((len(plain(r[c])) if c < len(r) else 0) for r in rows) for c in range(columns)]
    weights = [min(max(l, 4), 48) + 3 for l in lengths]
    available = A4[0] - 40 * mm
    widths = [available * w / sum(weights) for w in weights]
    data = [[Paragraph(cell, S["cellhead"] if r < header_rows else S["cell"]) for cell in row] + [""] * (columns - len(row))
            for r, row in enumerate(rows)]
    table = Table(data, colWidths=widths, repeatRows=header_rows, hAlign="LEFT")
    table.setStyle(TableStyle([
        ("GRID", (0, 0), (-1, -1), 0.35, RULE),
        ("BACKGROUND", (0, 0), (-1, header_rows - 1), HEAD_BG) if header_rows else ("BACKGROUND", (0, 0), (0, 0), colors.white),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("LEFTPADDING", (0, 0), (-1, -1), 4), ("RIGHTPADDING", (0, 0), (-1, -1), 4),
        ("TOPPADDING", (0, 0), (-1, -1), 2.5), ("BOTTOMPADDING", (0, 0), (-1, -1), 2.5),
    ]))
    return table


def render_code(text: str) -> XPreformatted:
    lines = []
    for line in text.rstrip("\n").split("\n"):
        wrapped = textwrap.wrap(line, CODE_WRAP, drop_whitespace=False, replace_whitespace=False) or [""]
        lines.extend(wrapped)
    return XPreformatted(esc(safe("\n".join(lines), MONO)), S["code"])


class Renderer:
    def __init__(self, base_dir: Path) -> None:
        self.base_dir = base_dir

    def render(self, tokens: list, start: int = 0, end: int | None = None, in_list: bool = False) -> list:
        end = len(tokens) if end is None else end
        out: list = []
        i = start
        width = A4[0] - 40 * mm
        while i < end:
            token = tokens[i]
            kind = token.type
            if kind == "heading_open":
                level = int(token.tag[1])
                text = inline(tokens[i + 1], BOLD)
                para = Paragraph(text, S[f"h{min(level, 4)}"])
                para._forge_heading = (level, plain(text))  # read by afterFlowable for TOC/bookmarks
                if level == 1 and out:
                    out.append(PageBreak())
                out.append(para)
                i += 3
            elif kind == "paragraph_open":
                out.append(Paragraph(inline(tokens[i + 1]), S["body"]))
                i += 3
            elif kind in ("bullet_list_open", "ordered_list_open"):
                close = _close_index(tokens, i)
                items = []
                j = i + 1
                while j < close:
                    if tokens[j].type == "list_item_open":
                        item_close = _close_index(tokens, j)
                        items.append(ListItem(self.render(tokens, j + 1, item_close, in_list=True), leftIndent=12))
                        j = item_close + 1
                    else:
                        j += 1
                ordered = kind == "ordered_list_open"
                out.append(ListFlowable(items, bulletType="1" if ordered else "bullet", start=token.attrs.get("start", 1) if ordered else None,
                                        bulletFontName=BODY, bulletFontSize=8.5 if ordered else 6, leftIndent=12,
                                        bulletColor=ACCENT, spaceAfter=4))
                i = close + 1
            elif kind in ("fence", "code_block"):
                out.append(render_code(token.content))
                i += 1
            elif kind == "table_open":
                close = _close_index(tokens, i)
                out.append(render_table(tokens[i:close]))
                out.append(Spacer(1, 8))
                i = close + 1
            elif kind == "blockquote_open":
                close = _close_index(tokens, i)
                inner = self.render(tokens, i + 1, close)
                quote = Table([[inner]], colWidths=[width - 10], hAlign="LEFT")
                quote.setStyle(TableStyle([("LINEBEFORE", (0, 0), (0, -1), 2, colors.HexColor("#6399e8")),
                                           ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#f6f8fb")),
                                           ("LEFTPADDING", (0, 0), (-1, -1), 9), ("TOPPADDING", (0, 0), (-1, -1), 5)]))
                out.append(quote)
                out.append(Spacer(1, 6))
                i = close + 1
            elif kind == "hr":
                out.append(Spacer(1, 4))
                line = Table([[""]], colWidths=[width], rowHeights=[1])
                line.setStyle(TableStyle([("LINEABOVE", (0, 0), (-1, -1), 0.5, RULE)]))
                out.append(line)
                out.append(Spacer(1, 4))
                i += 1
            elif kind == "html_block":
                out.extend(self.directive(token.content.strip(), width))
                i += 1
            elif kind == "inline":  # tight-list paragraph content
                out.append(Paragraph(inline(token), S["body"]))
                i += 1
            else:
                i += 1
        return out

    def directive(self, html: str, width: float) -> list:
        match = re.fullmatch(r"<!--\s*(include|diagram|chart):(\S+)\s*-->", html)
        if not match:
            return []
        kind, arg = match.groups()
        if kind == "include":
            path = (self.base_dir / arg).resolve()
            text = path.read_text(encoding="utf-8")
            text = re.sub(r"\A# .*\n", "", text, count=1)  # the including chapter supplies the H1
            return Renderer(path.parent).render(md.parse(text))
        if kind == "diagram":
            return {"system": diagram_system, "workflow": diagram_workflow}[arg](width)
        if kind == "chart":
            return chart_retrieval(width)
        return []


# --- document -------------------------------------------------------------------------------------


class Handbook(BaseDocTemplate):
    def __init__(self, path: Path) -> None:
        super().__init__(str(path), pagesize=A4, leftMargin=20 * mm, rightMargin=20 * mm, topMargin=20 * mm, bottomMargin=18 * mm,
                         title="FORGE Engineering Handbook", author="FORGE project", subject="Architecture, algorithms, evaluation and trade-offs")
        frame = Frame(self.leftMargin, self.bottomMargin, self.width, self.height, id="normal")
        # The running header is drawn at page END so a chapter's first page shows that chapter's title.
        self.addPageTemplates([PageTemplate(id="cover", frames=[frame], onPage=self._cover),
                               PageTemplate(id="body", frames=[frame], onPageEnd=self._decorate)])
        self.chapter = ""

    def _cover(self, canvas, doc) -> None:  # noqa: ANN001
        canvas.saveState()
        canvas.setFillColor(colors.HexColor("#0e1218"))
        canvas.rect(0, A4[1] - 120 * mm, A4[0], 120 * mm, stroke=0, fill=1)
        x = 20 * mm
        for i, color in enumerate(TEMPER):
            canvas.setFillColor(colors.HexColor(color))
            canvas.rect(x + i * 9 * mm, A4[1] - 40 * mm, 9 * mm, 5 * mm, stroke=0, fill=1)
        canvas.restoreState()

    def _decorate(self, canvas, doc) -> None:  # noqa: ANN001
        canvas.saveState()
        canvas.setFont(BODY, 7.5)
        canvas.setFillColor(MUTED)
        canvas.drawString(20 * mm, 10 * mm, "FORGE Engineering Handbook")
        canvas.drawRightString(A4[0] - 20 * mm, 10 * mm, f"{doc.page}")
        if self.chapter:
            canvas.drawRightString(A4[0] - 20 * mm, A4[1] - 12 * mm, safe(self.chapter, BODY))
        canvas.setStrokeColor(RULE)
        canvas.setLineWidth(0.4)
        canvas.line(20 * mm, 14 * mm, A4[0] - 20 * mm, 14 * mm)
        canvas.restoreState()

    def beforeDocument(self) -> None:
        # multiBuild lays the document out several times; front matter must not inherit the last chapter's title.
        self.chapter = ""

    def afterFlowable(self, flowable) -> None:  # noqa: ANN001
        heading = getattr(flowable, "_forge_heading", None)
        if not heading:
            return
        level, text = heading
        if level > 2:
            return
        key = f"h{level}-{self.seq.nextf('heading')}"
        self.canv.bookmarkPage(key)
        self.canv.addOutlineEntry(text, key, level=level - 1, closed=level > 1)
        if level == 1:
            self.chapter = text
        self.notify("TOCEntry", (level - 1, text, self.page, key))


def cover_page() -> list:
    generated = dt.date.today().isoformat()
    title = ParagraphStyle("title", fontName=BOLD, fontSize=34, leading=40, textColor=colors.white)
    subtitle = ParagraphStyle("subtitle", fontName=BODY, fontSize=14, leading=19, textColor=colors.HexColor("#b3bfcd"))
    return [
        Spacer(1, 32 * mm),
        Paragraph("FORGE", title),
        Paragraph("Engineering Handbook", subtitle),
        Paragraph("Agentic software-engineering assistant: ingestion, code-aware hybrid retrieval, LangGraph investigation "
                  "with verification, debugging, review, test generation and sandboxed execution.", subtitle),
        Spacer(1, 42 * mm),
        Paragraph(f"Generated {generated} by <font face='{MONO}'>scripts/generate_handbook.py</font> from "
                  f"<font face='{MONO}'>docs/handbook/*.md</font>, <font face='{MONO}'>docs/ARCHITECTURE.md</font>, "
                  f"<font face='{MONO}'>docs/DECISIONS.md</font> and <font face='{MONO}'>docs/EVALUATION.md</font>. "
                  "Every measurement comes from the JSON files in <font face='{MONO}'>docs/eval/</font>; anything not run is marked "
                  "<b>not run</b>.".replace("{MONO}", MONO), S["body"]),
        Spacer(1, 6),
        Paragraph("How to read this: Chapters 1–2 for the system, 4–9 for how each part works with code references, "
                  "3 for the reasoning behind each choice, 10–11 for what was measured and what is missing, 12 to rehearse.", S["body"]),
        NextPageTemplate("body"),
        PageBreak(),
    ]


def build() -> Path:
    chapters = sorted(HANDBOOK_DIR.glob("[0-9][0-9]-*.md"))
    if not chapters:
        raise SystemExit("No handbook sources in docs/handbook/")
    toc = TableOfContents(levelStyles=[S["toc0"], S["toc1"]], dotsMinLevel=0)
    story: list = cover_page()
    story.append(Paragraph("Contents", S["h1"]))
    story.append(toc)
    story.append(PageBreak())
    for path in chapters:
        flowables = Renderer(path.parent).render(md.parse(path.read_text(encoding="utf-8")))
        story.extend(flowables)
        story.append(PageBreak())
    doc = Handbook(OUTPUT)
    doc.multiBuild(story)
    return OUTPUT


if __name__ == "__main__":
    out = build()
    pages = len(re.findall(rb"/Type\s*/Page[^s]", out.read_bytes()))
    print(f"Wrote {out.relative_to(ROOT)} ({pages} pages, {out.stat().st_size // 1024} KB; body font {BODY}, code font {MONO})")
    sys.exit(0)
