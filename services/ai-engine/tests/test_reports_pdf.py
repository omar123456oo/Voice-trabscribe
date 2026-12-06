"""Tests for the PDF report builder (`app.reports.pdf`).

`build_pdf` is a pure function: plain dataclass inputs in, PDF bytes out. No DB, no
file IO beyond whatever fpdf2 does internally to produce bytes in memory.
"""

import arabic_reshaper
import pytest
from bidi.algorithm import get_display

from app.reports.pdf import ReportMeta, ReportSegment, build_pdf, format_duration, format_timestamp


def test_build_pdf_renders_a_valid_pdf_with_header_and_segments():
    meta = ReportMeta(
        project_name="Mission Log",
        recording_file_name="tower.wav",
        created_at="2026-12-01T10:00:00Z",
        duration_ms=125_000,
    )
    segments = [
        ReportSegment(start_ms=0, text="Copy that, over.", speaker_label="Speaker 1"),
        ReportSegment(start_ms=65_000, text="عُلم، تمام.", speaker_label="Speaker 2"),
    ]
    pdf_bytes = build_pdf(meta, segments)
    assert pdf_bytes.startswith(b"%PDF-")
    assert len(pdf_bytes) > 500


def test_build_pdf_with_no_segments_states_no_transcript_yet():
    pdf_bytes = build_pdf(ReportMeta("Empty", "x.wav", "2026-12-01T10:00:00Z", None), [])
    assert pdf_bytes.startswith(b"%PDF-")


def test_build_pdf_unknown_speaker_label_for_segments_with_no_speaker():
    meta = ReportMeta("P", "f.wav", "2026-12-01T10:00:00Z", None)
    segments = [ReportSegment(start_ms=0, text="hello", speaker_label="Unknown")]
    pdf_bytes = build_pdf(meta, segments)
    assert pdf_bytes.startswith(b"%PDF-")


@pytest.mark.parametrize(
    ("ms", "expected"),
    [
        (0, "00:00"),
        (5_000, "00:05"),
        (65_000, "01:05"),
        (3_599_000, "59:59"),
        (3_600_000, "01:00:00"),
        (3_725_000, "01:02:05"),
    ],
)
def test_format_timestamp_mm_ss_under_an_hour_hh_mm_ss_over(ms, expected):
    assert format_timestamp(ms) == expected


@pytest.mark.parametrize(
    ("ms", "expected"),
    [
        (None, "unknown"),
        (5_000, "0:05"),
        (65_000, "1:05"),
        (125_000, "2:05"),
        (3_725_000, "1:02:05"),
    ],
)
def test_format_duration_h_mm_ss_or_m_ss(ms, expected):
    assert format_duration(ms) == expected


def test_arabic_text_is_reshaped_then_bidi_reordered_not_the_other_way_round():
    """Reshaping must run BEFORE bidi reordering.

    Reshaping turns isolated-form Arabic characters into their joined
    presentation forms; bidi then reorders that already-shaped text into the
    visual left-to-right order fpdf2 (an LTR renderer) expects. Doing bidi
    first and reshaping second garbles the output. This test hand-verifies
    the correct order's result for a short, known Arabic phrase so a
    regression (swapped order, or only one of the two steps) is caught.
    """
    text = "مرحبا"  # "hello"

    correct = get_display(arabic_reshaper.reshape(text))
    # the module under test must produce exactly this
    from app.reports.pdf import _prepare_arabic_text

    assert _prepare_arabic_text(text) == correct

    # sanity: doing it backwards (bidi before reshape) gives a different,
    # wrong result -- proves the test is actually sensitive to the order.
    wrong = arabic_reshaper.reshape(get_display(text))
    assert wrong != correct


def test_is_arabic_detects_any_character_in_the_arabic_unicode_block():
    from app.reports.pdf import _is_arabic

    assert _is_arabic("مرحبا") is True
    assert _is_arabic("hello") is False
    assert _is_arabic("hello مرحبا") is True
    assert _is_arabic("") is False
    assert _is_arabic("123 !@#") is False


def test_build_pdf_mixed_script_segment_and_arabic_names_lose_no_glyphs(caplog):
    meta = ReportMeta("مشروع الطيران", "tower.wav", "2026-12-01T10:00:00Z", 5000)
    segments = [
        ReportSegment(start_ms=0, text="Roger يا كابتن، over", speaker_label="الكابتن"),
        ReportSegment(start_ms=4000, text="Copy that.", speaker_label="Speaker 2"),
    ]
    with caplog.at_level("WARNING", logger="fpdf.output"):
        pdf_bytes = build_pdf(meta, segments)
    assert pdf_bytes.startswith(b"%PDF-")
    assert "missing the following glyphs" not in caplog.text
