"""Errors that RPC methods raise. They map to JSON-RPC error responses."""


class EngineError(Exception):
    """Application error, sent to the client as JSON-RPC code -32000 with data.code."""

    def __init__(self, code: str, message: str, data: dict | None = None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.data = data or {}


class InvalidParams(Exception):
    """Invalid method parameters, sent as JSON-RPC code -32602."""
