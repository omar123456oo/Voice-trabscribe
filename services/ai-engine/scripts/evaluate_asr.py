"""Standalone WER/CER accuracy evaluation of the ASR engine on public FLEURS audio.

Downloads N test-split clips and their reference transcripts per requested language from the
`google/fleurs` dataset on the Hugging Face Hub (CC-BY-4.0, no login required), transcribes each
clip with `WhisperEngine` (the same wrapper the shipped app uses around faster-whisper), and
reports word error rate (WER) and character error rate (CER) against the FLEURS references.

This measures FLEURS *read-speech* accuracy only. It does NOT measure accuracy on Pilot/GCI
radio-traffic audio -- that has no public benchmark and cannot be measured until the project
owner supplies real recordings (none exist yet; see DEVELOPMENT_STATUS.md).

Not imported by the app. Not covered by pytest. A one-off CLI dev tool.

Usage:
    cd services/ai-engine
    uv run python scripts/evaluate_asr.py --lang ar --lang en --n 50
"""

import argparse
import csv
import re
import sys
import tarfile
import tempfile
import time
from pathlib import Path

import jiwer
from huggingface_hub import hf_hub_download

# `app` lives at services/ai-engine/app; running this script directly only puts scripts/ on
# sys.path, so add the project root explicitly.
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.transcription.whisper_engine import WhisperEngine, decode_to_pcm  # noqa: E402

FLEURS_REPO_ID = "google/fleurs"
MODEL_REPO = "Systran/faster-whisper-small"

# CLI --lang value -> (FLEURS config name, WhisperEngine language code)
LANG_CONFIGS: dict[str, tuple[str, str]] = {
    "ar": ("ar_eg", "ar"),
    "en": ("en_us", "en"),
}

_PUNCTUATION_RE = re.compile(r"[.,!?;:\"'()،؛؟]")
_WHITESPACE_RE = re.compile(r"\s+")


def load_references(config: str, n: int) -> list[tuple[str, str]]:
    """Return up to `n` (wav_filename, reference_transcript) pairs from FLEURS' test.tsv.

    FLEURS' per-config test.tsv has no header row. Columns are, in order: id, filename,
    raw_transcription, transcription (lowercased, punctuation-stripped), per-character word
    split, num_samples, gender. We use `raw_transcription` (column index 2) as the reference
    text, then apply our own `normalize` to both reference and hypothesis before scoring.
    """
    tsv_path = hf_hub_download(repo_id=FLEURS_REPO_ID, repo_type="dataset", filename=f"data/{config}/test.tsv")
    rows: list[tuple[str, str]] = []
    with open(tsv_path, encoding="utf-8") as f:
        for row in csv.reader(f, delimiter="\t"):
            rows.append((row[1], row[2]))
            if len(rows) >= n:
                break
    return rows


def extract_clips(config: str, wav_filenames: set[str], dest_dir: Path) -> dict[str, Path]:
    """Download FLEURS' test-split audio archive once, extracting only the requested clips.

    The archive is a single tar.gz per language (test.tar.gz, ~240-290 MB for ar_eg/en_us) with
    members named `test/<filename>.wav` -- there is no way to fetch individual clips without
    pulling the whole archive, so we download it once (cached by huggingface_hub across runs)
    and extract only the N members we actually need.
    """
    tar_path = hf_hub_download(
        repo_id=FLEURS_REPO_ID, repo_type="dataset", filename=f"data/{config}/audio/test.tar.gz"
    )
    wanted = {f"test/{name}" for name in wav_filenames}
    found: dict[str, Path] = {}
    with tarfile.open(tar_path, mode="r:gz") as tf:
        for member in tf:
            if member.name in wanted:
                tf.extract(member, path=dest_dir, filter="data")
                found[Path(member.name).name] = dest_dir / member.name
                if len(found) == len(wanted):
                    break
    return found


def normalize(text: str) -> str:
    """Lowercase, strip punctuation, collapse whitespace -- for fair WER/CER comparison.

    Whisper's output keeps casing and punctuation; FLEURS' raw_transcription does too. Applying
    the same normalization to both reference and hypothesis avoids penalizing the model for
    stylistic differences (casing, punctuation) that `jiwer` would otherwise count as errors.
    """
    text = text.lower()
    text = _PUNCTUATION_RE.sub("", text)
    return _WHITESPACE_RE.sub(" ", text).strip()


def evaluate_language(engine: WhisperEngine, lang: str, n: int) -> tuple[float, float, int]:
    """Run the full evaluation for one language. Returns (wer, cer, clip_count_scored)."""
    config, whisper_lang = LANG_CONFIGS[lang]
    print(f"[{lang}] loading {n} references from FLEURS test.tsv ({config}) ...")
    refs = load_references(config, n)
    wav_filenames = {name for name, _ in refs}

    with tempfile.TemporaryDirectory(prefix="fleurs_") as tmp:
        tmp_path = Path(tmp)
        print(f"[{lang}] downloading/extracting {len(wav_filenames)} clips from test.tar.gz ...")
        clip_paths = extract_clips(config, wav_filenames, tmp_path)

        hypotheses: list[str] = []
        references: list[str] = []
        t0 = time.monotonic()
        for i, (wav_name, ref_text) in enumerate(refs, start=1):
            wav_path = clip_paths.get(wav_name)
            if wav_path is None:
                print(f"[{lang}] WARNING: clip {wav_name} missing from archive, skipping")
                continue
            pcm = decode_to_pcm(wav_path)
            segments, _info = engine.transcribe(pcm, language=whisper_lang, initial_prompt=None)
            hyp_text = "".join(segment["text"] for segment in segments)
            hypotheses.append(normalize(hyp_text))
            references.append(normalize(ref_text))
            if i % 10 == 0 or i == len(refs):
                print(f"[{lang}] transcribed {i}/{len(refs)} clips ({time.monotonic() - t0:.0f}s elapsed)")

    wer = jiwer.wer(references, hypotheses)
    cer = jiwer.cer(references, hypotheses)
    return wer, cer, len(hypotheses)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--lang",
        action="append",
        choices=sorted(LANG_CONFIGS),
        required=True,
        dest="langs",
        help="Language to evaluate (repeatable), e.g. --lang ar --lang en.",
    )
    parser.add_argument("--n", type=int, default=50, help="Clip count per language (default: 50).")
    args = parser.parse_args()

    print(f"Loading model {MODEL_REPO!r} (compute_type=int8) ...")
    engine = WhisperEngine(model_dir=MODEL_REPO, compute_type="int8")

    results: dict[str, tuple[float, float, int]] = {}
    for lang in args.langs:
        results[lang] = evaluate_language(engine, lang, args.n)

    print()
    print(f"{'lang':<6}{'clips':>8}{'WER':>10}{'CER':>10}")
    for lang, (wer, cer, count) in results.items():
        print(f"{lang:<6}{count:>8}{wer:>10.3f}{cer:>10.3f}")


if __name__ == "__main__":
    main()
