"""Build docs/FORGE_User_Guide.pdf: a short guide to installing and using the FORGE desktop app.

Screenshots come from docs/user-guide/images (real runs on the demo repositories). Every number in the
text is taken from the app's own settings or from a measured run; nothing is estimated.

Needs reportlab 5.1.3 (not in requirements-dev):
    backend\\.venv\\Scripts\\python.exe scripts\\generate_user_guide.py
"""

from __future__ import annotations

from pathlib import Path

from reportlab.lib import colors
from reportlab.lib.enums import TA_LEFT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import (
    BaseDocTemplate,
    CondPageBreak,
    Flowable,
    Frame,
    Image,
    KeepTogether,
    ListFlowable,
    ListItem,
    NextPageTemplate,
    PageBreak,
    PageTemplate,
    Paragraph,
    Spacer,
    Table,
    TableStyle,
)

ROOT = Path(__file__).resolve().parents[1]
IMAGES = ROOT / "docs" / "user-guide" / "images"
OUT = ROOT / "docs" / "FORGE_User_Guide.pdf"

# Print palette: FORGE's iron and ash, on paper. Temper blue is darkened for text contrast on white.
INK = colors.HexColor("#161c25")
SUB = colors.HexColor("#566173")
RULE = colors.HexColor("#d5dbe3")
TINT = colors.HexColor("#f2f5f9")
ACCENT = colors.HexColor("#2d66bd")
BANDS = [("#ff7a2f", 5), ("#d4b35f", 5.5), ("#c58f58", 5.5), ("#a088db", 5), ("#6399e8", 5)]

PAGE_W, PAGE_H = A4
MARGIN_X = 22 * mm
FRAME_W = PAGE_W - 2 * MARGIN_X
TEXT_INSET = 78  # right indent for running text, so lines stay near 75 characters


def register_fonts() -> tuple[str, str]:
    fonts = Path("C:/Windows/Fonts")
    try:
        for style, file in {"normal": "segoeui.ttf", "bold": "segoeuib.ttf", "italic": "segoeuii.ttf", "boldItalic": "segoeuiz.ttf"}.items():
            pdfmetrics.registerFont(TTFont(f"Body-{style}", str(fonts / file)))
        pdfmetrics.registerFontFamily("Body", normal="Body-normal", bold="Body-bold", italic="Body-italic", boldItalic="Body-boldItalic")
        pdfmetrics.registerFont(TTFont("Mono", str(fonts / "consola.ttf")))
        return "Body", "Mono"
    except Exception:  # not on Windows: fall back to the built-in PDF fonts
        return "Helvetica", "Courier"


BODY, MONO = register_fonts()
BOLD = "Body-bold" if BODY == "Body" else "Helvetica-Bold"
BODY_REG = "Body-normal" if BODY == "Body" else "Helvetica"

base = dict(fontName=BODY_REG, textColor=INK, alignment=TA_LEFT)
S = {
    "body": ParagraphStyle("body", fontSize=10, leading=15, spaceAfter=6, rightIndent=TEXT_INSET, **base),
    "lead": ParagraphStyle("lead", fontSize=12.5, leading=18, spaceAfter=10, rightIndent=TEXT_INSET, textColor=SUB, fontName=BODY_REG),
    "h1": ParagraphStyle("h1", fontName=BOLD, fontSize=19, leading=24, spaceBefore=4, spaceAfter=8, textColor=INK),
    "h2": ParagraphStyle("h2", fontName=BOLD, fontSize=12, leading=16, spaceBefore=12, spaceAfter=4, textColor=INK),
    "caption": ParagraphStyle("caption", fontSize=8.5, leading=12, textColor=SUB, spaceBefore=4, spaceAfter=12, fontName=BODY_REG),
    "cell": ParagraphStyle("cell", fontSize=9, leading=13, **base),
    "cellhead": ParagraphStyle("cellhead", fontName=BOLD, fontSize=9, leading=13, textColor=INK),
    "note": ParagraphStyle("note", fontSize=9.5, leading=14, **base),
    "title": ParagraphStyle("title", fontName=BOLD, fontSize=34, leading=40, textColor=INK, spaceAfter=6),
    "meta": ParagraphStyle("meta", fontSize=9.5, leading=14, textColor=SUB, spaceAfter=18, fontName=BODY_REG),
}


def code(text: str) -> str:
    return f'<font name="{MONO}" size="9">{text}</font>'


def P(text: str, style: str = "body") -> Paragraph:
    return Paragraph(text, S[style])


def bullets(items: list[str], numbered: bool = False) -> ListFlowable:
    return ListFlowable(
        [ListItem(P(item), leftIndent=14, value=i + 1 if numbered else None) for i, item in enumerate(items)],
        bulletType="1" if numbered else "bullet",
        start=1 if numbered else None,
        bulletFontName=BOLD if numbered else BODY_REG,
        bulletFontSize=9.5 if numbered else 8,
        bulletColor=ACCENT if numbered else SUB,
        leftIndent=14,
        bulletDedent=12 if numbered else 10,
        spaceAfter=4,
    )


def shot(name: str, caption: str, width: float = FRAME_W) -> KeepTogether:
    path = IMAGES / f"{name}.png"
    img = Image(str(path))
    img.drawWidth, img.drawHeight = width, img.imageHeight * width / img.imageWidth
    framed = Table([[img]], colWidths=[width], style=TableStyle([
        ("BOX", (0, 0), (-1, -1), 0.6, RULE),
        ("LEFTPADDING", (0, 0), (-1, -1), 0), ("RIGHTPADDING", (0, 0), (-1, -1), 0),
        ("TOPPADDING", (0, 0), (-1, -1), 0), ("BOTTOMPADDING", (0, 0), (-1, -1), 0),
    ]), hAlign="LEFT")
    return KeepTogether([framed, P(caption, "caption")])


def table(rows: list[list[str]], widths: list[float], header: bool = True) -> Table:
    data = [[P(c, "cellhead" if header and r == 0 else "cell") for c in row] for r, row in enumerate(rows)]
    style = [
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("LEFTPADDING", (0, 0), (-1, -1), 0), ("RIGHTPADDING", (0, 0), (-1, -1), 10),
        ("TOPPADDING", (0, 0), (-1, -1), 5), ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
        ("LINEBELOW", (0, 0), (-1, -2), 0.5, RULE),
    ]
    if header:
        style.append(("LINEBELOW", (0, 0), (-1, 0), 0.9, INK))
    return Table(data, colWidths=widths, style=TableStyle(style), hAlign="LEFT", spaceAfter=10)


def note(text: str) -> Table:
    return Table([[P(text, "note")]], colWidths=[FRAME_W - TEXT_INSET], style=TableStyle([
        ("BACKGROUND", (0, 0), (-1, -1), TINT),
        ("BOX", (0, 0), (-1, -1), 0.5, RULE),
        ("LEFTPADDING", (0, 0), (-1, -1), 10), ("RIGHTPADDING", (0, 0), (-1, -1), 10),
        ("TOPPADDING", (0, 0), (-1, -1), 7), ("BOTTOMPADDING", (0, 0), (-1, -1), 8),
    ]), hAlign="LEFT", spaceBefore=4, spaceAfter=10)


def draw_mark(canvas, x: float, y: float, width: float, height: float) -> None:
    """FORGE's mark: a bar of steel in the five tempering colours (DESIGN.md)."""
    unit = width / sum(w for _, w in BANDS)
    for colour, w in BANDS:
        canvas.setFillColor(colors.HexColor(colour))
        canvas.rect(x, y, w * unit + 0.2, height, stroke=0, fill=1)
        x += w * unit


class Mark(Flowable):
    def __init__(self, width: float, height: float):
        super().__init__()
        self.width, self.height = width, height

    def draw(self):
        draw_mark(self.canv, 0, 0, self.width, self.height)


def on_page(canvas, doc) -> None:
    canvas.saveState()
    draw_mark(canvas, MARGIN_X, PAGE_H - 14 * mm, 20, 7.5)
    canvas.setFont(BOLD, 8.5)
    canvas.setFillColor(INK)
    canvas.drawString(MARGIN_X + 27, PAGE_H - 14 * mm + 0.6, "FORGE")
    canvas.setFont(BODY_REG, 8.5)
    canvas.setFillColor(SUB)
    canvas.drawString(MARGIN_X + 60, PAGE_H - 14 * mm + 0.6, "User guide")
    canvas.drawRightString(PAGE_W - MARGIN_X, 12 * mm, str(doc.page))
    canvas.setStrokeColor(RULE)
    canvas.setLineWidth(0.5)
    canvas.line(MARGIN_X, PAGE_H - 17 * mm, PAGE_W - MARGIN_X, PAGE_H - 17 * mm)
    canvas.restoreState()


def on_cover(canvas, doc) -> None:
    canvas.saveState()
    canvas.setFont(BODY_REG, 8.5)
    canvas.setFillColor(SUB)
    canvas.drawRightString(PAGE_W - MARGIN_X, 12 * mm, "1")
    canvas.restoreState()


def story() -> list:
    s: list = []
    W = FRAME_W

    # --- Cover and overview ------------------------------------------------------------------------
    s += [Spacer(1, 18 * mm), Mark(78, 29), Spacer(1, 16)]
    s += [P("FORGE user guide", "title")]
    s += [P("Ask questions about an unfamiliar codebase, debug it and review it, and get answers you can "
            "check line by line.", "lead")]
    s += [P("FORGE 0.3.0 for Windows · December 2026<br/>© 2026 Shlok Salgaonkar. Free to use for non-commercial "
            "purposes under the PolyForm Strict License 1.0.0; copying, changing or redistributing it is not permitted.", "meta")]

    s += [P("What FORGE does", "h2")]
    s += [P("FORGE reads a repository you give it, indexes the code on your computer, and then investigates "
            "your questions the way a careful engineer would: it plans, searches the code, drafts an answer "
            "and checks every statement against the code it cites. Each statement carries a verdict, each "
            "citation opens the exact file and lines, and anything FORGE could not support is flagged instead "
            "of guessed. Proposed fixes are shown as diffs and are never applied to your files.")]

    s += [P("What you need", "h2")]
    s += [table([
        ["You need", "Why"],
        ["Windows 10 or 11, 64-bit", "FORGE is a desktop app (tested on Windows 11). The installer is about 190 MB."],
        ["An API key", "From Google Gemini, OpenAI or Anthropic. Only for investigations: Ask, Debug, Review and "
                       "Tests. Indexing, search and browsing work without one."],
        ["An internet connection", "To download the search models once, and for every investigation."],
        ["Docker Desktop (optional)", "Only to run generated or existing tests, which always run inside a container."],
    ], [W * 0.30, W * 0.70])]

    s += [P("In this guide", "h2")]
    s += [table([
        ["Install and first run", "2"], ["Add a repository", "3"], ["Ask a question", "4"], ["Debug a bug", "5"],
        ["Review code and generate tests", "6"], ["Search and History", "7"], ["Good to know and troubleshooting", "8"],
    ], [W * 0.5, W * 0.1], header=False)]

    # --- Install --------------------------------------------------------------------------------------
    s += [NextPageTemplate("page"), PageBreak()]
    s += [P("Install and first run", "h1")]
    s += [bullets([
        f"Download {code('FORGE.Setup.0.3.0.exe')} from the Releases page of github.com/SYzelphar/FORGE (if your "
        "browser says the file is not commonly downloaded, choose <b>Keep</b>) and run it. Windows may show "
        "<b>Windows protected your PC</b>: the installer is not code-signed, so SmartScreen does not know it. "
        "Click <b>More info</b>, then <b>Run anyway</b>.",
        "Accept the license (PolyForm Strict 1.0.0: free for non-commercial use), then choose where to install. "
        "FORGE installs for your Windows user only and needs no administrator rights.",
        "On the first start FORGE opens <b>Settings</b>. Choose your provider, paste its API key and click "
        "<b>Save and restart FORGE</b>. The page says where to get a key. Keys are encrypted by Windows, and each "
        "is only ever sent to its own provider.",
    ], numbered=True)]
    s += [Spacer(1, 4), shot("settings", "The Settings window (menu: FORGE &gt; Settings…, or Ctrl+,). Each provider keeps its own key.", width=W * 0.42)]
    s += [P("Without a key", "h2")]
    s += [P("You can still add repositories, browse their files and use Search. Investigation tabs show a notice "
            "that points to Settings.")]
    s += [P("Where FORGE keeps things", "h2")]
    s += [P(f"Everything lives in {code('%APPDATA%\\FORGE')}: your repositories, indexes, investigation history, the "
            f"downloaded models and {code('backend.log')}. The FORGE menu has <b>Open data folder</b> and "
            "<b>Open backend log</b>. Uninstalling FORGE leaves this folder in place; delete it yourself to "
            "remove everything.")]
    s += [note("<b>Only your own window can talk to FORGE.</b> The app starts its engine on a random local port "
               "with a fresh secret for every launch, so other programs and websites on your computer get "
               "refused.")]

    s += [P("Getting around", "h2")]
    s += [P("Press <b>Ctrl+K</b> and type part of a name to jump to a file, a function, a past run or another "
            "repository. <b>Alt+1</b> to <b>Alt+7</b> switch between the tabs.")]

    # --- Add a repository -------------------------------------------------------------------------------
    s += [PageBreak(), P("Add a repository", "h1")]
    s += [P("Click <b>New repository</b> at the top left and choose one of two sources:")]
    s += [bullets([
        "<b>Upload a ZIP</b> of the source: up to 50 MB uploaded, 200 MB extracted and 5,000 files.",
        "<b>Clone from Git</b>: an https address on github.com, gitlab.com or bitbucket.org, optionally with a "
        "branch. FORGE makes a shallow clone without submodules or LFS downloads.",
    ])]
    s += [shot("new-repository", "Two ways to add code. Archives with unsafe paths, links or extreme compression are refused.")]
    s += [P("FORGE then copies the code, skips dependencies, build output and anything in .gitignore, parses "
            "it with Tree-sitter and builds a search index. A progress bar of six stations (Acquire, Scan, "
            "Parse, Store, Embed, Index) shows where it is. The first time, FORGE downloads its embedding "
            "model (about 130 MB). Repository content is treated as data: nothing in it is run while indexing.")]
    s += [shot("overview", "Overview: every file, grouped by folder. The more files depend on one, the bigger its square.", width=W * 0.86)]
    s += [P("Lines show which file imports which. Hover a file to trace them, click it to read it below the map, and drag or Ctrl+scroll to move "
            "around. The colours mean the same everywhere in FORGE: blue is code, pink is tests, amber is docs and "
            "grey is configuration.")]

    # --- Ask ----------------------------------------------------------------------------------------------
    s += [PageBreak(), P("Ask a question", "h1")]
    s += [P("Open the <b>Ask</b> tab, type a question in plain words and click <b>Investigate</b> (or press "
            "Ctrl+Enter). The suggestions under the box come from the repository itself. While it runs, "
            "<b>Agent activity</b> on the right shows each stage, from Intake to Final, and every search FORGE "
            "makes, and the code map lights up the files it is reading. If verification finds a gap, FORGE "
            "researches again, up to three rounds. <b>Stop</b> ends the run at once.")]
    s += [shot("ask-result", "A finished answer. Hover a chip such as E1 to preview its code; click it to open that evidence "
                             "on the right.", width=W * 0.7)]
    s += [P("Reading the result", "h2")]
    s += [bullets([
        "<b>Confidence</b> (high, medium or low) with its reasons, and what the run used: research rounds, "
        "tool calls, LLM calls, tokens and time.",
        "<b>Replay</b>: press play to watch the finished run again on the code map, step by step.",
        "<b>The answer</b>, written only from retrieved code. Each chip names the evidence behind a statement.",
        "<b>Claims</b>: every statement checked against its cited evidence. The summary line shows the verdicts; "
        "it opens by itself when a claim is not fully supported.",
        "<b>Statements FORGE could not verify</b> and <b>Missing information</b> appear when they apply.",
    ])]
    s += [table([
        ["Claim kind", "Meaning"],
        ["Fact", "Stated directly by the cited code."],
        ["Inference", "Follows from the cited code, but is not written there word for word."],
        ["Hypothesis", "Plausible, not confirmed by the evidence. Treat it as a lead."],
        ["Not found", "What you asked about is not in the code FORGE searched (not proof it exists nowhere)."],
    ], [W * 0.22, W * 0.78])]
    s += [P("Verdicts are <b>Supported</b>, <b>Partly supported</b> or <b>Not supported</b>. A red, struck-through "
            "chip cites evidence that does not exist; FORGE reports it as a failed check.")]

    # --- Debug --------------------------------------------------------------------------------------------
    s += [PageBreak(), P("Debug a bug", "h1")]
    s += [P("Open <b>Debug</b>, describe what goes wrong and, if you have one, paste the stack trace. FORGE maps "
            "the trace's frames to files in the repository before it calls the LLM, so it starts reading where "
            "the error surfaced.")]
    s += [shot("debug-result", "A finished debug run: the ranked root cause with its evidence, the proposed fix as a "
                               "diff, and on the right the evidence, with the stack-trace lines marked.")]
    s += [P("The result reads top to bottom: the <b>problem</b> in one paragraph, the <b>error signals</b> taken "
            "from your trace, the <b>likely root causes</b> with their evidence, the <b>proposed fix</b>, the "
            "<b>files affected</b> by it (from the call and import graph), possible <b>side effects</b> and "
            "<b>how to verify</b> the fix.")]
    s += [note("<b>FORGE never changes your files.</b> The fix is tagged “not applied to the repository”. Use "
               f"<b>Copy patch</b> and apply it yourself, for example with {code('git apply')}. An edit whose "
               "original code was not found exactly once in the file is listed under Rejected edits instead "
               "of being shown as a diff.")]

    # --- Review and Tests -----------------------------------------------------------------------------------
    s += [PageBreak(), P("Review code and generate tests", "h1")]
    s += [P("Review", "h2")]
    s += [P("In <b>Review</b>, pick an indexed file (optionally a line range) or paste a snippet, and add a focus "
            "such as error handling or security if you like. Python files also get deterministic checks on "
            "their syntax tree. Findings come in two groups: <b>Confirmed problems</b>, proven by a rule or "
            "quoted from the exact lines and judged supported, and <b>Potential risks</b>, which depend on "
            "context the reviewer could not see. The most serious finding comes first.")]
    s += [P("Tests", "h2")]
    s += [P("In <b>Tests</b>, find a Python function, method or class and click <b>Generate tests</b>. FORGE "
            "writes a pytest file, checks it against the real code, and lists its assumptions and any suspected "
            "bugs. You can edit it, <b>Save edits</b>, then <b>Run in sandbox</b>. The <b>Sandbox</b> panel also "
            "runs the repository's own tests; <b>Install dependencies</b> is the only step that uses the "
            "network, and only accepts pre-built packages from PyPI.")]
    s += [shot("tests", "Tests with a target picked. This computer had Docker stopped, so the Sandbox panel says "
                        "so and its buttons stay disabled.", width=W * 0.86)]
    s += [note("<b>Running tests needs Docker.</b> Tests run only inside a container with no network, a read-only "
               "copy of the code and CPU, memory and time limits; there is no way to run them outside it. Start "
               "Docker Desktop, then build FORGE's sandbox image once from a copy of the FORGE source: "
               f"{code('docker build -t forge-runner:py312 -f docker/runner.Dockerfile docker')}. The Tests tab shows "
               "this command when the image is missing.")]

    # --- Search and History ---------------------------------------------------------------------------------
    s += [PageBreak(), P("Search and History", "h1")]
    s += [P("<b>Search</b> runs the same retrieval the investigations use, without the LLM, so you can see why a "
            "piece of code was found. Each result shows its scores from every stage.")]
    s += [table([
        ["Mode", "What it does"],
        ["Auto", "FORGE's default: hybrid search with reranking for exact names and terms, semantic search for prose."],
        ["Semantic", "Meaning-based search with the bge-small embedding model."],
        ["Keyword", "BM25 over code-aware tokens: best for exact identifiers."],
        ["Hybrid", "Both lists merged by Reciprocal Rank Fusion."],
        ["Hybrid + rerank", "Hybrid, then a cross-encoder reorders the top results."],
    ], [W * 0.22, W * 0.78])]
    s += [P("The first search that uses reranking downloads the reranker model (about 1.1 GB) once.")]
    s += [shot("search", "Search: the route Auto chose, how long each stage took, and every hit's scores.")]
    s += [P("<b>History</b> lists every run in the repository with its request, status, confidence, rounds and "
            "tokens. Click a row to reopen the run exactly as it finished, evidence included.")]
    s += [shot("history", "History: one row per run. Opening a row moves you to its tab.")]

    # --- Good to know ----------------------------------------------------------------------------------------
    s += [PageBreak(), P("Good to know", "h1")]
    s += [P("Privacy", "h2")]
    s += [P("Your code stays on your computer: indexing and search run locally. For an investigation, your "
            "request and the code FORGE retrieved for it (snippets, file outlines, call sites) are sent to "
            "the provider you chose, with your key. The only other network use is downloading the models, cloning "
            "repositories you ask for, and installing test dependencies when you click that button.")]
    s += [P("Cost", "h2")]
    s += [P("Your provider bills API use to the account the key belongs to. Every result shows its LLM calls and "
            "tokens: the Ask run in this guide used 2 LLM calls and 8,559 tokens (Gemini), and debug runs averaged "
            "3.4 LLM calls in FORGE's debugging benchmark.")]
    s += [P("Limits", "h2")]
    s += [P("FORGE answers only from the code it retrieved, and it can still be wrong. The chips and verdicts are "
            "there so you can check: open the evidence before you rely on an answer. FORGE's published test results "
            "were measured with Gemini; OpenAI and Anthropic models may do better or worse.")]
    s += [P("Troubleshooting", "h1"), Spacer(1, 2)]
    s += [table([
        ["You see", "What to do"],
        ["Windows protected your PC", "The installer is not code-signed. Click More info, then Run anyway."],
        ["Investigations need an LLM", "Add an API key in FORGE &gt; Settings… and let FORGE restart."],
        ["Key not accepted, or no credit left", "Check the key and the billing page at your provider, then save the key "
                                                "again in FORGE &gt; Settings…"],
        ["… did not answer in time", "Nothing to do: FORGE tries again by itself, up to five attempts, and says "
                                          "so in Agent activity. A timed-out call takes two minutes; Stop gives up at once."],
        ["Docker is not available", "Start Docker Desktop and wait until it is running. FORGE checks again every "
                                    "30 seconds; System status (bottom left) has a Refresh button."],
        ["The sandbox image is not built", "Build it once with the command on page 6."],
        ["A Git address is refused", "Use an https address on github.com, gitlab.com or bitbucket.org."],
        ["An upload is refused", "Keep the ZIP under 50 MB, 200 MB extracted and 5,000 files."],
        ["Anything else", f"FORGE &gt; Open backend log ({code('%APPDATA%\\FORGE\\backend.log')}) shows what the "
                          "engine was doing."],
    ], [W * 0.32, W * 0.68])]
    return s


def build() -> None:
    doc = BaseDocTemplate(
        str(OUT), pagesize=A4, title="FORGE user guide", author="Shlok Salgaonkar", subject="Installing and using the FORGE desktop app",
        leftMargin=MARGIN_X, rightMargin=MARGIN_X, topMargin=24 * mm, bottomMargin=20 * mm,
    )
    frame = Frame(MARGIN_X, 20 * mm, FRAME_W, PAGE_H - 44 * mm, id="body", leftPadding=0, rightPadding=0, topPadding=0, bottomPadding=0)
    doc.addPageTemplates([PageTemplate("cover", frames=[frame], onPage=on_cover), PageTemplate("page", frames=[frame], onPage=on_page)])
    doc.build(story())
    print(f"wrote {OUT.relative_to(ROOT)} ({OUT.stat().st_size // 1024} KB)")


if __name__ == "__main__":
    build()
