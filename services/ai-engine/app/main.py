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
from app.database.engine import init_database, schema_revision
from app.processing.registry import build_job_manager
from app.recording.live import LiveRecordings, recover_live_recordings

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
    try:
        db = init_database(data_dir)
    except Exception:
        log.exception("database initialisation failed")
        return 2
    server = RpcServer()
    server.attach(proto_out)
    jobs = build_job_manager(db, data_dir, server.notify)
    jobs.recover_interrupted()
    recover_live_recordings(db, data_dir)
    live = LiveRecordings(db, data_dir)
    ctx = EngineContext(data_dir=data_dir, db=db, jobs=jobs, live=live)
    register_methods(server, ctx)
    server.notify("engine.ready", {"engineVersion": __version__, "schemaRevision": schema_revision(db)})
    log.info("engine ready (data dir: %s)", data_dir)

    jobs.start()
    server.serve(utf8_stdin(), proto_out)
    log.info("engine stopping")
    jobs.stop()
    live.close_all()
    db.dispose()
    return 0


if __name__ == "__main__":
    sys.exit(main())
