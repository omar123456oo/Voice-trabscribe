# Reports (PDF export) + Settings Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Fill in the two nav-bar screens that have stood as `planned-state` placeholders since Phase 1 (`reports`, originally slated for Phase 6; `settings`, originally slated for Phase 3): a Reports screen that exports a recording's transcript to a readable, correctly-shaped Arabic/English PDF, and a Settings screen for the UI language and theme preference — both of which already have a fully working, already-tested engine RPC behind them (`settings.get`/`settings.set`; nothing for reports yet).

**Architecture:** Settings needs no new engine work at all — `app/database/repositories/settings.py` and the `settings.get`/`settings.set` RPCs, plus the renderer's `TranslationService.setLang()` (which already persists through `settings:set` and switches the UI live), were built in earlier phases and never given a screen. This plan's Settings task is renderer-only. Reports needs one new engine module: a pure PDF-building function (`app/reports/pdf.py`) fed already-existing `Project`/`Recording`/`TranscriptSegment`/`Speaker` rows (no new model, no AI inference — this is a text-layout operation, not a job that needs the `JobManager`'s cancellation/progress machinery, so it is a synchronous RPC, `reports.export`, that writes the file directly and returns once done, the same way `recordings.peaks` or `audio.probe` are synchronous today rather than queued jobs). The renderer's Reports screen picks a recording, picks a save destination via the existing `dialog.showSaveDialog` pattern (`pickBackupDestination`'s sibling), and calls `reports.export`.

**Tech Stack:** Phase 1-4 stack + `fpdf2` (MIT) for PDF layout, `arabic-reshaper` and `python-bidi` (both needed for correct Arabic letter-joining and right-to-left ordering — fpdf2 does not shape Arabic glyphs on its own) — verify each library's exact current licence before adding it (this project's standing rule: commercial-redistributable licences only; `python-bidi` has had licence changes across major versions, confirm the installed version's licence file says what PyPI's listing says before trusting it).

**Spec:** `docs/superpowers/plans/2026-12-04-roadmap.md` §5 (Phase 6 row, "PDF reports" / Phase 3 row, "Settings"). User's explicit PDF-content requirements (gathered via direct question, this session): full sequential transcript text, speaker-labelled (`Speaker 1`, `Speaker 2`, â€¦ when known), recording metadata (project name, date, duration), and a timestamp before each segment.

## Global Constraints

- All Phase 1-4 constraints still apply (no network listener, UTF-8, cross-platform, no mock data, commercial-redistributable licences only, never overwrite original audio or transcript data).
- `reports.export` is **read-only** with respect to every existing table — it must never write, update, or delete a `TranscriptSegment`, `Speaker`, `Recording`, or `Project` row. It only reads and writes a new PDF file at a caller-chosen path.
- A segment's displayed text is `edited_text ?? original_text` (same rule the transcript panel already uses) — the PDF reflects the user's edits, not the raw AI output, since the edited text is what the user considers correct.
- Speaker labelling: segments are grouped by `speaker_id` in order of first appearance in the recording and labelled `Speaker 1`, `Speaker 2`, â€¦ (using each `Speaker.display_name` instead of the number if one has been set); a segment with `speaker_id IS NULL` (diarization never run, or not yet aligned) is labelled `Unknown`. This must work correctly for a recording that has never been diarized (all segments `Unknown`) â€” diarization is not a prerequisite for exporting a report.
- Timestamp format: `[mm:ss]` for a recording under one hour, `[hh:mm:ss]` for one hour or over (derived from each segment's `start_ms`), placed immediately before that segment's speaker label and text.
- Arabic and English segments can appear in the same recording (code-switching) â€” each segment's text must be shaped/ordered correctly for its own content regardless of what precedes or follows it in the document; mixing must not corrupt either language's rendering.
- The exported PDF's file name must never collide with or overwrite the recording's original or enhanced audio files â€” it is a new, caller-chosen path via a save dialog with overwrite confirmation (same UX as the existing project-backup export), not an auto-derived path written without confirmation.
- Settings changes (language, theme) take effect immediately in the running UI (already true today for language via `TranslationService.setLang()`; the theme setting must get the same "immediate effect, not just persisted" treatment).

## Review Focus

1. **A recording with zero transcript segments** (never transcribed) exported to PDF: must produce a valid, openable PDF stating there's no transcript yet, not crash or produce a 0-byte/corrupt file.
2. **A recording that has never been diarized** exported to PDF: every segment must render labelled `Unknown`, not crash on a null `speaker_id`, and not silently skip segments.
3. **A transcript containing both Arabic and English segments back-to-back**: each must render in its own correct script direction and shaping; a one-language-only PDF library default (no bidi/reshaping) would garble the Arabic â€” this is the single most likely failure mode for this feature given the app's bilingual purpose.
4. **The save dialog is cancelled**: `reports.export`'s renderer-side caller must not call the engine at all (no half-written file, no spurious error toast) when the user cancels the destination picker — same behavior as the existing project-backup export's cancel path.
5. **Switching the UI language or theme while a dialog or long-running screen is open** (e.g. the Reports or model-manager screen): the change must apply without requiring an app restart or losing the user's in-progress state on that screen.

---

### Task 1: PDF report builder (pure function)

**Files:**
- Create: `services/ai-engine/app/reports/__init__.py`
- Create: `services/ai-engine/app/reports/pdf.py`
- Modify: `services/ai-engine/pyproject.toml` (add `fpdf2`, `arabic-reshaper`, `python-bidi`)
- Test: `services/ai-engine/tests/test_reports_pdf.py`

**Interfaces:**
- Produces: `@dataclass(frozen=True) ReportSegment: start_ms: int; text: str; speaker_label: str` (already-resolved display values — no DB types in this module, so it stays unit-testable without a database).
- Produces: `@dataclass(frozen=True) ReportMeta: project_name: str; recording_file_name: str; created_at: str; duration_ms: int | None`.
- Produces: `build_pdf(meta: ReportMeta, segments: list[ReportSegment]) -> bytes` — returns the finished PDF's raw bytes (caller writes them to disk; keeps this module free of file-path/IO concerns, matching Task 2's thin-handler pattern used throughout this codebase). Renders: a header block from `meta` (project name, file name, formatted date, formatted duration `h:mm:ss`/`m:ss`), then one line per segment: `[<timestamp>] <speaker_label>: <text>` with the timestamp format from Global Constraints, Arabic text passed through `arabic_reshaper.reshape()` then `bidi.algorithm.get_display()` before being handed to fpdf2, English text passed through unchanged. Detect per-segment script by checking for any character in the Arabic Unicode block (U+0600-U+06FF) rather than trusting a `language` field that may be `null`/`"auto"`.
- Produces: `build_pdf` with an empty `segments` list renders a page stating no transcript exists yet (Review Focus 1) rather than an empty body.

- [ ] **Step 1: Write the failing test**

```python
def test_build_pdf_renders_a_valid_pdf_with_header_and_segments():
    meta = ReportMeta(project_name="Mission Log", recording_file_name="tower.wav", created_at="2026-12-01T10:00:00Z", duration_ms=125_000)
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

def test_build_pdf_formats_timestamps_mm_ss_under_an_hour_hh_mm_ss_over():
    # drive the internal timestamp-formatting helper directly: 65_000ms -> "01:05";
    # 3_725_000ms -> "01:02:05"
    ...

def test_build_pdf_unknown_speaker_label_for_segments_with_no_speaker():
    meta = ReportMeta("P", "f.wav", "2026-12-01T10:00:00Z", None)
    segments = [ReportSegment(start_ms=0, text="hello", speaker_label="Unknown")]
    pdf_bytes = build_pdf(meta, segments)
    assert pdf_bytes.startswith(b"%PDF-")
```

- [ ] **Step 2: Run test to verify it fails** — `uv run pytest tests/test_reports_pdf.py -v` — expect FAIL, `ModuleNotFoundError`.

- [ ] **Step 3: Verify `fpdf2`/`arabic-reshaper`/`python-bidi`'s current licences** (PyPI listing + the installed package's own `LICENSE`/`COPYING` file — `python-bidi` in particular has changed licence across major versions) before adding them. If any is not commercial-redistributable, find a substitute and record the substitution as a ledger ruling (same diligence as every model-source decision in the Phase 4 plan).

- [ ] **Step 4: Add the three dependencies.** Run: `cd services/ai-engine && uv add fpdf2 arabic-reshaper python-bidi`.

- [ ] **Step 5: Implement `ReportSegment`, `ReportMeta`, `build_pdf`** per the Interfaces block. Use `fpdf2`'s Unicode font support (ship or reference a bundled Unicode TTF capable of Arabic glyphs — check whether a suitable font is already vendored anywhere in this repo for the renderer's own Arabic UI text; if not, fpdf2 ships with a core-font fallback that does NOT support Arabic, so a real Unicode+Arabic-capable TTF must be added — verify its licence the same way as Step 3 before vendoring it).

- [ ] **Step 6: Run test to verify it passes.**

- [ ] **Step 7: Commit.**

```bash
git add services/ai-engine/pyproject.toml services/ai-engine/uv.lock services/ai-engine/app/reports services/ai-engine/tests/test_reports_pdf.py
git commit -m "feat(engine): PDF report builder with Arabic/English mixed-script support"
```

---

### Task 2: `reports.export` RPC

**Files:**
- Create: `services/ai-engine/app/reports/handlers.py`
- Modify: `services/ai-engine/app/api/methods.py` (register `reports.export`)
- Test: `services/ai-engine/tests/test_reports_handlers.py`

**Interfaces:**
- Consumes: `build_pdf`/`ReportMeta`/`ReportSegment` from Task 1.
- Produces: `export_report(ctx: EngineContext, recording_id: str, dest_path: str) -> dict` — loads the `Recording` and its `Project` (raising `EngineError("NOT_FOUND", ...)` via the existing repo `.get()` calls if missing), loads every `TranscriptSegment` for the recording ordered by `seq`, builds the speaker-label map per the Global Constraints' first-appearance-ordering rule (reading each segment's `Speaker` row for `display_name` where `speaker_id` is set), calls `build_pdf`, writes the bytes to `dest_path` (validated via `storage.resolve_inside` is NOT appropriate here since `dest_path` is a user-chosen location outside the data directory, picked by a native save dialog — validate instead that it ends in `.pdf` and its parent directory exists and is writable, raising `EngineError("INVALID_PARAMS", ...)` otherwise), returns `{"sizeBytes": N}`.
- Produces: RPC `reports.export(recordingId: str, destPath: str) -> {sizeBytes: number}`, registered as `server.register("reports.export", reports_export)` following the file's existing registration style.

- [ ] **Step 1: Write the failing test**

```python
def test_export_report_writes_a_pdf_file_with_known_speaker_labels(tmp_path):
    # seed a recording with 2 transcript segments, one speaker renamed to "Tower"
    dest = tmp_path / "out.pdf"
    result = export_report(ctx, recording_id, str(dest))
    assert dest.exists()
    assert dest.read_bytes().startswith(b"%PDF-")
    assert result["sizeBytes"] == dest.stat().st_size

def test_export_report_labels_unknown_when_recording_never_diarized(tmp_path):
    # segments with speaker_id = None
    ...

def test_export_report_rejects_non_pdf_destination(tmp_path):
    with pytest.raises(EngineError):
        export_report(ctx, recording_id, str(tmp_path / "out.txt"))
```

- [ ] **Step 2: Run test to verify it fails.**

- [ ] **Step 3: Implement `export_report`** per the Interfaces block, following the existing repo-query and `EngineError` conventions used throughout `app/api/methods.py` and `app/transcription/handlers.py`.

- [ ] **Step 4: Register `reports.export` in `methods.py`.**

- [ ] **Step 5: Run test to verify it passes.**

- [ ] **Step 6: Commit.**

```bash
git add services/ai-engine/app/reports/handlers.py services/ai-engine/app/api/methods.py services/ai-engine/tests/test_reports_handlers.py
git commit -m "feat(engine): reports.export RPC"
```

---

### Task 3: Shared contracts + desktop save-dialog wiring

**Files:**
- Modify: `packages/shared-contracts/src/channels.ts` (`'reports:export'` channel + `ENGINE_METHOD` entry)
- Modify: `apps/desktop/src/main/dialogs.ts` (`pickReportDestination`)
- Modify: `apps/desktop/src/main/ipc/register-ipc.ts` (wire `reports:export` through the dialog, same shape as `projects:export`'s `pickBackupDestination` wiring at line ~235)

**Interfaces:**
- Produces: channel `'reports:export'` (request `{recordingId: uuid, defaultName: z.string()}.strict()`, response `{sizeBytes: count}`) — the main process answers this itself first (shows the save dialog) before calling the engine, exactly like `'projects:export'` does today; if the dialog is cancelled, the channel resolves with a distinguishable "cancelled" result (check how `'projects:export'`'s existing cancel path signals this back to the renderer — follow the same convention, don't invent a new one) so the renderer never calls the engine or shows an error toast on cancel (Review Focus 4).
- Produces: `pickReportDestination(win: BrowserWindow | null, defaultName: string): Promise<string | null>` in `dialogs.ts`, same shape as `pickBackupDestination` but `filters: [{ name: 'PDF document', extensions: ['pdf'] }]` and ensuring the returned path ends in `.pdf`.

- [ ] **Step 1: Add the channel/schema and `ENGINE_METHOD` entry to `channels.ts`.**
- [ ] **Step 2: Implement `pickReportDestination` in `dialogs.ts`.**
- [ ] **Step 3: Wire `'reports:export'` in `register-ipc.ts`**, matching `'projects:export'`'s cancel-handling convention exactly.
- [ ] **Step 4: Run the existing contract/unit test suites.** Run: `npm test --workspace=packages/shared-contracts && npm test --workspace=apps/desktop`.
- [ ] **Step 5: Commit.**

```bash
git add packages/shared-contracts/src/channels.ts apps/desktop/src/main/dialogs.ts apps/desktop/src/main/ipc/register-ipc.ts
git commit -m "feat(contracts,desktop): reports:export channel and save-dialog wiring"
```

---

### Task 4: Renderer — Reports screen

**Files:**
- Create: `apps/desktop/src/renderer/app/modules/reports/reports.component.{ts,html,scss,spec.ts}`
- Modify: `apps/desktop/src/renderer/app/app.routes.ts` (replace the `planned('reports', ...)` stub with the real component)

**Interfaces:**
- Consumes: `recordings:list`/`projects:list` (already existing channels, for the recording picker), `reports:export` from Task 3.
- Produces: `ReportsComponent` — a project/recording picker (reuse whatever picker pattern `transcribe-dialog.component.ts` or `import-audio.component.ts` already uses for choosing a recording), an "Export PDF" button that calls `reports:export` with a sensible `defaultName` (e.g. `<project name> - <recording file name>`), and a success/cancelled/error state shown inline (no toast on cancel, per Review Focus 4).

- [ ] **Step 1: Write the failing test**

```typescript
it('does not call reports:export when the save dialog is cancelled', () => {
  // main resolves 'reports:export' with its cancelled signal; assert no error state shown
});

it('shows a success state with the file size after a successful export', () => {
  // mock reports:export resolving {sizeBytes: 1234}; assert success message rendered
});
```

- [ ] **Step 2: Run test to verify it fails.**
- [ ] **Step 3: Implement `ReportsComponent`** per the Interfaces block.
- [ ] **Step 4: Replace the `reports` route's `planned(...)` entry in `app.routes.ts`** with the real component.
- [ ] **Step 5: Run test to verify it passes.**
- [ ] **Step 6: Commit.**

```bash
git add apps/desktop/src/renderer/app/modules/reports apps/desktop/src/renderer/app/app.routes.ts
git commit -m "feat(desktop): Reports screen — export a recording's transcript to PDF"
```

---

### Task 5: Renderer — Settings screen

**Files:**
- Create: `apps/desktop/src/renderer/app/modules/settings/settings.component.{ts,html,scss,spec.ts}`
- Modify: `apps/desktop/src/renderer/app/app.routes.ts` (replace the `planned('settings', ...)` stub)
- Modify: wherever the app's theme (light/dark/system) is currently applied, if anywhere (check for an existing theme-application mechanism — e.g. a CSS class on `<html>`/`<body>` or a service — before adding a second one; if none exists yet, add the minimal one: a service that reads `settings:get`'s `ui.theme` on startup and toggles a CSS class, mirroring `TranslationService`'s `init()`/`apply()` shape).

**Interfaces:**
- Consumes: `settings:get`/`settings:set` (already existing, fully working channels), `TranslationService.setLang()` (already existing — just call it from the UI).
- Produces: `SettingsComponent` — a language radio/select (English/Arabic) calling `translationService.setLang(...)`, a theme radio/select (light/dark/system) calling `settings:set` with `{key: 'ui.theme', value}` and immediately applying the theme (Review Focus 5 — no restart required).

- [ ] **Step 1: Write the failing test**

```typescript
it('changing the language select calls TranslationService.setLang and updates visible text immediately', () => { ... });
it('changing the theme select persists via settings:set and applies without a restart', () => { ... });
```

- [ ] **Step 2: Run test to verify it fails.**
- [ ] **Step 3: Implement `SettingsComponent`** (and the minimal theme-application service, if none exists) per the Interfaces block.
- [ ] **Step 4: Replace the `settings` route's `planned(...)` entry in `app.routes.ts`** with the real component.
- [ ] **Step 5: Run test to verify it passes.**
- [ ] **Step 6: Commit.**

```bash
git add apps/desktop/src/renderer/app/modules/settings apps/desktop/src/renderer/app/app.routes.ts
git commit -m "feat(desktop): Settings screen — language and theme, both apply immediately"
```

---

### Task 6: E2E coverage + DEVELOPMENT_STATUS.md

**Files:**
- Modify: `apps/desktop/test/fixtures/fake-engine/app/main.py` (fake `reports.export`, `settings.get`/`settings.set` if not already faked)
- Create: `apps/desktop/e2e/reports.spec.ts`, `apps/desktop/e2e/settings.spec.ts`
- Modify: `apps/desktop/e2e/launch.spec.ts` (repoint `nav-reports`/`nav-settings` planned-state assertions now that Tasks 4/5 replace them with real screens)
- Modify: `DEVELOPMENT_STATUS.md`

**Interfaces:**
- Consumes: everything from Tasks 1-5.
- Produces: an e2e flow for Reports (transcribe a fixture recording via the fake engine, export it, assert a `.pdf`-suffixed path was requested and `reports:export` was called with the right `recordingId`) and for Settings (switch language, assert visible text changes; switch theme, assert the applied CSS class changes), both without restarting the app.

- [ ] **Step 1: Extend the fake engine** with `reports.export` (writing a minimal valid PDF stub file is enough for the fake — the real PDF correctness is Task 1's unit tests' job) and confirm `settings.get`/`settings.set` are already faked (check — these predate this plan).
- [ ] **Step 2: Write `reports.spec.ts` and `settings.spec.ts`** per the Interfaces block.
- [ ] **Step 3: Run the e2e suite to verify it fails**, then close any gap it reveals in Tasks 1-5 (fix in the owning task, note it there).
- [ ] **Step 4: Fix `launch.spec.ts`'s `nav-reports`/`nav-settings` planned-state assertions.**
- [ ] **Step 5: Run the e2e suite to verify it passes.**
- [ ] **Step 6: Update `DEVELOPMENT_STATUS.md`** — mark Reports and Settings implemented; note the font/licence choice made in Task 1 and any known limitation (e.g. PDF export requires a transcript to exist; an empty-transcript export states so rather than failing).
- [ ] **Step 7: Commit.**

```bash
git add apps/desktop/test/fixtures/fake-engine apps/desktop/e2e DEVELOPMENT_STATUS.md
git commit -m "test(desktop): e2e reports and settings flows, status docs"
```
