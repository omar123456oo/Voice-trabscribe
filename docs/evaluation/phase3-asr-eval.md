# Phase 3 Task 11: ASR accuracy evaluation on public FLEURS audio

Status: done, non-gating. This measures transcription accuracy on public read-speech audio.
It does **not** measure accuracy on Pilot/GCI radio-traffic audio — see "Scope and limits" below.

## What was run

Script: `services/ai-engine/scripts/evaluate_asr.py` (standalone dev CLI, not imported by the
app, not covered by `pytest`).

```bash
cd services/ai-engine
uv run python scripts/evaluate_asr.py --lang ar --lang en --n 50
```

- Model: `Systran/faster-whisper-small` (the catalog's `"small"` model), loaded via the app's own
  `WhisperEngine` (`services/ai-engine/app/transcription/whisper_engine.py`), `compute_type="int8"`,
  CPU inference, 4 `cpu_threads` (the engine's defaults).
- Dataset: [`google/fleurs`](https://huggingface.co/datasets/google/fleurs) (CC-BY-4.0, no login
  required), `test` split, configs `ar_eg` (Egyptian Arabic) and `en_us` (US English).
- Clips: 50 per language, taken in file order from each config's `test.tsv` (the first 50 rows).
- Reference text: FLEURS' `raw_transcription` column. Both reference and Whisper's hypothesis
  text were lowercased, had punctuation stripped, and had whitespace collapsed before scoring
  (the script's `normalize()`), so WER/CER reflect word/character-content errors rather than
  casing or punctuation-style differences.
- Metrics: `jiwer.wer()` and `jiwer.cer()` (installed `jiwer` version reports no `__version__`
  attribute; API surface confirmed via `dir(jiwer)` before use — plain `wer`/`cer` functions are
  present and were used as-is).
- Audio decode path: the same FFmpeg-based `decode_to_pcm` the engine itself uses — no bypass.

## Results (actual measured run, 2026-12-05)

| Language | Clips | WER   | CER   |
|----------|------:|------:|------:|
| Arabic (`ar_eg`) | 50 | 0.274 | 0.075 |
| English (`en_us`) | 50 | 0.101 | 0.045 |

Raw script output:

```
lang     clips       WER       CER
ar          50     0.274     0.075
en          50     0.101     0.045
```

Per-language transcription time (CPU, int8, excluding one-time model/archive download): Arabic
50 clips in 185s (~3.7s/clip), English 50 clips in 349s (~7.0s/clip). The full run, including a
one-time ~243 MB `ar_eg` test-audio archive download, a ~290 MB `en_us` archive download, and the
`small` model download, completed in a single session in well under 30 minutes wall-clock.

## Scope and limits

**This measures FLEURS read-speech accuracy only.** FLEURS clips are studio-quality recordings of
native speakers reading prepared sentences aloud — they have none of the characteristics of real
Pilot/GCI radio traffic (radio-band audio quality, transmission noise, clipped/compressed speech,
call-sign and phraseology-heavy vocabulary, rapid turn-taking, overlapping Arabic/English
code-switching mid-utterance).

**Real-world Pilot/GCI radio-traffic transcription accuracy is unmeasured and cannot be measured
yet.** No owner-supplied Pilot/GCI recordings exist in this project as of this writing (confirmed
in `DEVELOPMENT_STATUS.md`: "No owner-supplied recordings exist. Tests use generated tones and
Chromium's fake microphone." / "No owner-supplied Pilot / GCI radio recordings exist yet, so
real-world transcription accuracy (WER/CER, Arabic/English code-switching) is unmeasured."). This
FLEURS evaluation is a proxy for general ASR competence in Arabic and English, not a substitute
for that measurement. Real accuracy numbers on radio traffic can only be produced once the project
owner supplies real recordings.

## Reproducing

```bash
cd services/ai-engine
uv run python scripts/evaluate_asr.py --lang ar --lang en --n 50
```

Clip count and languages are configurable via `--n` and repeatable `--lang` (`ar`/`en`, mapped to
FLEURS configs `ar_eg`/`en_us`). `huggingface_hub` caches the downloaded FLEURS archives and the
model, so a re-run after the first is faster.
