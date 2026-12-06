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

Font: bundled `fonts/NotoNaskhArabic-Regular.ttf` (Google Noto Naskh Arabic,
SIL Open Font License 1.1 -- see `fonts/NotoNaskhArabic-Regular.LICENSE.txt`
for the exact upstream copyright/license text). That font covers Arabic
script but not Latin letters, so Latin/ASCII text (timestamps, speaker
labels, English segments) is rendered with fpdf2's built-in Helvetica core
font instead; the two are mixed within a line via back-to-back `write()`
calls.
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
_ARABIC_FONT_FAMILY = "NotoNaskhArabic"
_LATIN_FONT_FAMILY = "helvetica"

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


def _register_arabic_font(pdf: FPDF) -> None:
    pdf.add_font(_ARABIC_FONT_FAMILY, style="", fname=str(_ARABIC_FONT_PATH))


def _write_mixed_script_line(pdf: FPDF, prefix: str, body: str, size: int = 11) -> None:
    """Write `prefix` (always Latin/ASCII) then `body` (Arabic- or Latin-rendered) on one line."""
    pdf.set_font(_LATIN_FONT_FAMILY, size=size)
    pdf.write(_LINE_HEIGHT_MM, prefix)

    if _is_arabic(body):
        pdf.set_font(_ARABIC_FONT_FAMILY, size=size)
        pdf.write(_LINE_HEIGHT_MM, _prepare_arabic_text(body))
    else:
        pdf.set_font(_LATIN_FONT_FAMILY, size=size)
        pdf.write(_LINE_HEIGHT_MM, body)

    pdf.ln(_LINE_HEIGHT_MM)


def build_pdf(meta: ReportMeta, segments: list[ReportSegment]) -> bytes:
    """Render `meta` + `segments` to a PDF and return its raw bytes.

    Caller owns all file-path/IO concerns (writing the bytes to disk, naming,
    etc.) -- this function never touches the filesystem beyond loading the
    bundled font.
    """
    pdf = FPDF(orientation="P", unit="mm", format="A4")
    pdf.set_auto_page_break(auto=True, margin=15)
    _register_arabic_font(pdf)
    pdf.add_page()

    # Header block.
    pdf.set_font(_LATIN_FONT_FAMILY, style="B", size=16)
    pdf.cell(0, 10, "Transcript Report", new_x="LMARGIN", new_y="NEXT")

    pdf.set_font(_LATIN_FONT_FAMILY, size=11)
    pdf.cell(0, 7, f"Project: {meta.project_name}", new_x="LMARGIN", new_y="NEXT")
    pdf.cell(0, 7, f"Recording: {meta.recording_file_name}", new_x="LMARGIN", new_y="NEXT")
    pdf.cell(0, 7, f"Created: {_format_created_at(meta.created_at)}", new_x="LMARGIN", new_y="NEXT")
    pdf.cell(0, 7, f"Duration: {format_duration(meta.duration_ms)}", new_x="LMARGIN", new_y="NEXT")
    pdf.ln(4)

    if not segments:
        pdf.set_font(_LATIN_FONT_FAMILY, style="I", size=11)
        pdf.cell(0, 7, "No transcript available yet.", new_x="LMARGIN", new_y="NEXT")
        return bytes(pdf.output())

    pdf.set_font(_LATIN_FONT_FAMILY, style="B", size=12)
    pdf.cell(0, 8, "Transcript", new_x="LMARGIN", new_y="NEXT")
    pdf.ln(1)

    for segment in segments:
        prefix = f"[{format_timestamp(segment.start_ms)}] {segment.speaker_label}: "
        _write_mixed_script_line(pdf, prefix, segment.text)

    return bytes(pdf.output())
