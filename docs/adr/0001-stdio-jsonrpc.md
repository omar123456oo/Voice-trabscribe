# ADR 0001: JSON-RPC 2.0 over stdio between Electron and the AI engine

**Status:** Accepted (2026-12-04)

## Context

The Electron main process must call the Python AI engine. The spec requires local-only communication and forbids exposing the engine on network interfaces.

## Options

1. Local HTTP server on 127.0.0.1. Simple to debug, but it opens a port that any local process can reach, and firewall prompts appear on Windows.
2. Named pipes / Unix sockets. Local only, but the code differs per platform.
3. JSON-RPC 2.0 over the child process's stdin/stdout. No socket. Only the parent process can talk to the engine. Same code on Windows and Linux.

## Decision

Option 3. Each message is one UTF-8 JSON object on one line. The engine reserves stdout for protocol frames and sends all logs to stderr and a log file. The engine redirects `sys.stdout` to stderr so a stray `print()` from a library cannot corrupt the protocol.

## Consequences

- Large binary data (audio) is never sent over the channel. Only file paths are sent.
- Long jobs report progress with JSON-RPC notifications (from Phase 2).
