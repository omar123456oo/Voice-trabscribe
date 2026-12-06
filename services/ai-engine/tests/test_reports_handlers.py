"""reports.export: read-only PDF export of a recording's transcript."""

import subprocess

import pytest
from sqlalchemy import func, select

from app.core.errors import EngineError
from app.database.engine import session_scope
from app.database.models import Speaker, TranscriptSegment
from app.reports.handlers import _speaker_labels, export_report


def _add_segments(eng, recording_id, rows):
    with session_scope(eng) as s:
        for seq, (start_ms, text, speaker_id) in enumerate(rows):
            s.add(
                TranscriptSegment(
                    recording_id=recording_id,
                    seq=seq,
                    start_ms=start_ms,
                    end_ms=start_ms + 500,
                    original_text=text,
                    speaker_id=speaker_id,
                )
            )


def _add_speaker(eng, recording_id, label, display_name=None):
    with session_scope(eng) as s:
        sp = Speaker(recording_id=recording_id, label=label, display_name=display_name)
        s.add(sp)
        s.flush()
        return sp.id


def _pdf_text(path):
    try:
        return subprocess.run(["pdftotext", str(path), "-"], capture_output=True, text=True, check=True).stdout
    except FileNotFoundError:
        pytest.skip("pdftotext not available")


def test_export_report_writes_pdf_with_display_name_and_numbered_speakers(env_with_recording, tmp_path):
    ctx, rid = env_with_recording
    tower = _add_speaker(ctx.db, rid, "0", display_name="Tower")
    other = _add_speaker(ctx.db, rid, "1")
    _add_segments(ctx.db, rid, [(0, "Cleared to land.", tower), (2000, "Copy, landing.", other)])
    dest = tmp_path / "out.pdf"

    result = export_report(ctx.db, rid, str(dest))

    assert dest.read_bytes().startswith(b"%PDF-")
    assert result["sizeBytes"] == dest.stat().st_size
    text = _pdf_text(dest)
    assert "Tower: Cleared to land." in text
    assert "Speaker 2: Copy, landing." in text
    assert "Project: p" in text and "Recording: a.wav" in text


def test_export_report_uses_edited_text_over_original(env_with_transcribed_and_edited_recording, tmp_path):
    ctx, rid = env_with_transcribed_and_edited_recording
    dest = tmp_path / "out.pdf"
    export_report(ctx.db, rid, str(dest))
    assert "Unknown: hello there" in _pdf_text(dest)


def test_export_report_labels_unknown_when_never_diarized(env_with_recording, tmp_path):
    ctx, rid = env_with_recording
    _add_segments(ctx.db, rid, [(0, "one", None), (1000, "two", None)])
    dest = tmp_path / "out.pdf"
    export_report(ctx.db, rid, str(dest))
    text = _pdf_text(dest)
    assert "Unknown: one" in text and "Unknown: two" in text


def test_export_report_with_no_segments_states_no_transcript(env_with_recording, tmp_path):
    ctx, rid = env_with_recording
    dest = tmp_path / "out.pdf"
    export_report(ctx.db, rid, str(dest))
    assert "No transcript available yet." in _pdf_text(dest)


def test_export_report_is_read_only(env_with_transcribed_and_edited_recording, tmp_path):
    ctx, rid = env_with_transcribed_and_edited_recording
    with session_scope(ctx.db) as s:
        before = [(x.id, x.original_text, x.edited_text, x.updated_at) for x in s.scalars(select(TranscriptSegment))]
    export_report(ctx.db, rid, str(tmp_path / "out.pdf"))
    with session_scope(ctx.db) as s:
        after = [(x.id, x.original_text, x.edited_text, x.updated_at) for x in s.scalars(select(TranscriptSegment))]
        assert s.scalar(select(func.count()).select_from(Speaker)) == 0
    assert before == after


@pytest.mark.parametrize("name", ["out.txt", "out"])
def test_export_report_rejects_non_pdf_destination(env_with_recording, tmp_path, name):
    ctx, rid = env_with_recording
    with pytest.raises(EngineError) as e:
        export_report(ctx.db, rid, str(tmp_path / name))
    assert e.value.code == "INVALID_PARAMS"


def test_export_report_rejects_missing_folder_and_relative_path(env_with_recording, tmp_path):
    ctx, rid = env_with_recording
    for bad in (str(tmp_path / "nope" / "out.pdf"), "out.pdf"):
        with pytest.raises(EngineError) as e:
            export_report(ctx.db, rid, bad)
        assert e.value.code == "INVALID_PARAMS"


def test_export_report_unknown_recording(env_with_recording, tmp_path):
    ctx, _ = env_with_recording
    with pytest.raises(EngineError) as e:
        export_report(ctx.db, "00000000-0000-0000-0000-000000000000", str(tmp_path / "out.pdf"))
    assert e.value.code == "NOT_FOUND"


def test_export_report_overwrites_existing_pdf(env_with_recording, tmp_path):
    ctx, rid = env_with_recording
    dest = tmp_path / "out.pdf"
    dest.write_bytes(b"old")
    export_report(ctx.db, rid, str(dest))
    assert dest.read_bytes().startswith(b"%PDF-")
    assert not list(tmp_path.glob(".out.pdf.tmp-*"))


def test_speaker_labels_number_by_first_appearance_and_skip_blank_names():
    class Seg:
        def __init__(self, sid):
            self.speaker_id = sid

    class Sp:
        def __init__(self, name):
            self.display_name = name

    segs = [Seg("b"), Seg(None), Seg("a"), Seg("b"), Seg("c")]
    labels = _speaker_labels(segs, {"a": Sp("  "), "b": Sp(None), "c": Sp("Viper")})
    assert labels == {"b": "Speaker 1", "a": "Speaker 2", "c": "Viper"}


def test_reports_export_rpc_writes_pdf(engine, tmp_path):
    from tests.test_transcripts_rpc import _seed

    _, recording_id, _ = _seed(tmp_path)
    dest = tmp_path / "rpc.pdf"
    result = engine.call("reports.export", {"recordingId": recording_id, "destPath": str(dest)})["result"]
    assert result["sizeBytes"] == dest.stat().st_size
    err = engine.call("reports.export", {"recordingId": recording_id, "destPath": str(tmp_path / "x.txt")})["error"]
    assert err["data"]["code"] == "INVALID_PARAMS"
