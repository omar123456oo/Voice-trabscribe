"""Pure PDF report builder for a recording's transcript.

`build_pdf` has zero database/file-IO dependencies by design: it takes plain
dataclasses in and returns PDF bytes out. The caller (a thin RPC handler, per
this codebase's usual pattern) is responsible for resolving DB rows into
`ReportMeta`/`ReportSegment` and for writing the returned bytes to disk.

Arabic handling
----------------
This app transcribes Arabic/English (and code-switched mixes). Arabic text in
the PDF must render as real joined, right-to-left script -- not disconnected
or reversed glyphs. fpdf2's built-in core fonts cannot render Arabic at all,
so a Unicode TTF with Arabic coverage is bundled in `fonts/` and loaded via
`FPDF.add_font()`.

Two-step pipeline, order matters:

1. `arabic_reshaper.reshape(text)` -- turns isolated-form Arabic characters
   into their correctly joined presentation forms (initial/medial/final/
   isolated shapes).
2. `bidi.algorithm.get_display(text)` -- reorders that *already-shaped* text
   into visual left-to-right order, because fpdf2 always draws left-to-right
   regardless of the text's logical direction.

Doing step 2 before step 1 produces garbled output -- see
`tests/test_reports_pdf.py` for a regression test on this specific ordering.

Per-segment script detection checks for any character in the Arabic Unicode
block (U+0600-U+06FF) rather than trusting a `language` field, since segments
can be "auto"-detected or null.

Fonts: bundled Google Noto Sans (Latin, regular + bold) and Noto Naskh Arabic,
all SIL Open Font License 1.1 (licence texts in `fonts/`). Noto Sans is the main
font and Noto Naskh Arabic is registered as an fpdf2 fallback font, so every
glyph -- including Latin and Arabic mixed inside one segment, an Arabic project
name, or an Arabic speaker name -- is drawn from whichever font has it. Any
string containing Arabic (header values, labels, segment text) goes through the
reshape-then-bidi pipeline before rendering.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

import arabic_reshaper
from bidi.algorithm import get_display
from fpdf import FPDF

_FONT_DIR = Path(__file__).resolve().parent / "fonts"
_ARABIC_FONT_PATH = _FONT_DIR / "NotoNaskhArabic-Regular.ttf"
_ARABIC_BOLD_FONT_PATH = _FONT_DIR / "NotoNaskhArabic-Bold.ttf"
_ARABIC_FONT_FAMILY = "NotoNaskhArabic"
_LATIN_FONT_FAMILY = "NotoSans"
_LATIN_FONT_PATHS = {"": _FONT_DIR / "NotoSans-Regular.ttf", "B": _FONT_DIR / "NotoSans-Bold.ttf"}

_ARABIC_BLOCK_START = "؀"
_ARABIC_BLOCK_END = "ۿ"

_LINE_HEIGHT_MM = 7.0


@dataclass(frozen=True)
class ReportSegment:
    """One already-resolved transcript line, ready to render as-is."""

    start_ms: int
    text: str
    speaker_label: str


@dataclass(frozen=True)
class ReportMeta:
    """Header info for a report. `duration_ms` may be unknown (`None`)."""

    project_name: str
    recording_file_name: str
    created_at: str
    duration_ms: int | None


def _is_arabic(text: str) -> bool:
    """True if any character in `text` falls in the Arabic Unicode block (U+0600-U+06FF)."""
    return any(_ARABIC_BLOCK_START <= ch <= _ARABIC_BLOCK_END for ch in text)


def _prepare_arabic_text(text: str) -> str:
    """Reshape (join glyph forms) THEN bidi-reorder (visual LTR order) -- in that order."""
    return get_display(arabic_reshaper.reshape(text))


def format_timestamp(ms: int) -> str:
    """`mm:ss` under an hour, `hh:mm:ss` (zero-padded) at or over an hour."""
    total_seconds = ms // 1000
    hours, rem = divmod(total_seconds, 3600)
    minutes, seconds = divmod(rem, 60)
    if hours > 0:
        return f"{hours:02d}:{minutes:02d}:{seconds:02d}"
    return f"{minutes:02d}:{seconds:02d}"


def format_duration(ms: int | None) -> str:
    """`m:ss` under an hour, `h:mm:ss` at or over an hour; `"unknown"` if `ms` is `None`."""
    if ms is None:
        return "unknown"
    total_seconds = ms // 1000
    hours, rem = divmod(total_seconds, 3600)
    minutes, seconds = divmod(rem, 60)
    if hours > 0:
        return f"{hours}:{minutes:02d}:{seconds:02d}"
    return f"{minutes}:{seconds:02d}"


def _format_created_at(created_at: str) -> str:
    """Best-effort human-readable rendering of an ISO-8601 timestamp; falls back to the raw string."""
    try:
        dt = datetime.fromisoformat(created_at.replace("Z", "+00:00"))
    except ValueError:
        return created_at
    return dt.strftime("%Y-%m-%d %H:%M:%S UTC")


def _shape(text: str) -> str:
    """Reshape + bidi-reorder `text` if it contains any Arabic; otherwise return it unchanged."""
    return _prepare_arabic_text(text) if _is_arabic(text) else text


def _register_fonts(pdf: FPDF) -> None:
    for style, path in _LATIN_FONT_PATHS.items():
        pdf.add_font(_LATIN_FONT_FAMILY, style=style, fname=str(path))
    pdf.add_font(_ARABIC_FONT_FAMILY, style="", fname=str(_ARABIC_FONT_PATH))
    pdf.add_font(_ARABIC_FONT_FAMILY, style="B", fname=str(_ARABIC_BOLD_FONT_PATH))
    pdf.set_fallback_fonts([_ARABIC_FONT_FAMILY], exact_match=False)


def _line(pdf: FPDF, text: str, height: float = _LINE_HEIGHT_MM) -> None:
    # Re-select the font every line: after an Arabic (fallback-font) line fpdf2 would otherwise
    # write the next line's Latin text and digits with no font.
    family, style, size = pdf.font_family, pdf.font_style, pdf.font_size_pt
    pdf.font_family = ""
    pdf.set_font(family, style=style, size=size)
    pdf.multi_cell(0, height, _shape(text), new_x="LMARGIN", new_y="NEXT")


def build_pdf(meta: ReportMeta, segments: list[ReportSegment]) -> bytes:
    """Render `meta` + `segments` to a PDF and return its raw bytes.

    Caller owns all file-path/IO concerns (writing the bytes to disk, naming,
    etc.) -- this function never touches the filesystem beyond loading the
    bundled font.
    """
    pdf = FPDF(orientation="P", unit="mm", format="A4")
    pdf.set_auto_page_break(auto=True, margin=15)
    _register_fonts(pdf)
    pdf.add_page()

    pdf.set_font(_LATIN_FONT_FAMILY, style="B", size=16)
    _line(pdf, "Transcript Report", 10)

    pdf.set_font(_LATIN_FONT_FAMILY, size=11)
    _line(pdf, f"Project: {meta.project_name}")
    _line(pdf, f"Recording: {meta.recording_file_name}")
    _line(pdf, f"Created: {_format_created_at(meta.created_at)}")
    _line(pdf, f"Duration: {format_duration(meta.duration_ms)}")
    pdf.ln(4)

    if not segments:
        _line(pdf, "No transcript available yet.")
        return bytes(pdf.output())

    pdf.set_font(_LATIN_FONT_FAMILY, style="B", size=12)
    _line(pdf, "Transcript", 8)
    pdf.ln(1)

    pdf.set_font(_LATIN_FONT_FAMILY, size=11)
    for segment in segments:
        _line(pdf, f"[{format_timestamp(segment.start_ms)}] {segment.speaker_label}: {segment.text}")

    return bytes(pdf.output())
