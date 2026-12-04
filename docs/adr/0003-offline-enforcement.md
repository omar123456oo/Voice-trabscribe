# ADR 0003: Enforce offline operation

**Status:** Accepted (2026-12-04)

## Context

The spec forbids cloud processing, telemetry and runtime downloads. Libraries such as Hugging Face Hub try to download files by default.

## Decision

- The Electron session cancels every request whose scheme is not `app:`, `file:`, `data:`, `blob:` or `devtools:`.
- The renderer is served from a custom `app://` protocol with a strict Content-Security-Policy.
- The engine starts with `HF_HUB_OFFLINE=1` and `TRANSFORMERS_OFFLINE=1`, and loads models only from the local model directory.
- No component opens a listening socket.
- Fonts and assets are bundled. No CDN references.

## Consequences

- Model installation uses offline packages copied by the user (Phase 3).
- The end-to-end suite is run with networking disabled to prove the rule.
