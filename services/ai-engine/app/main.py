"""Engine entrypoint: python -m app.main --data-dir <path>."""

import argparse
import logging
import os
import sys
from pathlib import Path

from app import __version__
from app.api.methods import EngineContext, register_methods
from app.api.rpc import RpcServer
from app.core.logging import setup_logging
from app.core.stdio import protect_stdout, utf8_stdin

log = logging.getLogger("app.main")


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    p = argparse.ArgumentParser(prog="ovi-engine")
    p.add_argument("--data-dir", required=True, type=Path)
    p.add_argument("--log-level", default="INFO")
    return p.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    # Offline guarantee for any library that would otherwise download models.
    os.environ.setdefault("HF_HUB_OFFLINE", "1")
    os.environ.setdefault("TRANSFORMERS_OFFLINE", "1")

    proto_out = protect_stdout()
    args = parse_args(argv)
    setup_logging(args.log_level)

    data_dir: Path = args.data_dir.resolve()
    data_dir.mkdir(parents=True, exist_ok=True)
    ctx = EngineContext(data_dir=data_dir)

    server = RpcServer()
    register_methods(server, ctx)
    server.attach(proto_out)
    server.notify("engine.ready", {"engineVersion": __version__, "schemaRevision": None})
    log.info("engine ready (data dir: %s)", data_dir)

    server.serve(utf8_stdin(), proto_out)
    log.info("engine stopping")
    return 0


if __name__ == "__main__":
    sys.exit(main())
