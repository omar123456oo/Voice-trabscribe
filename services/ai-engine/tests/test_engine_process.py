import subprocess
import sys
import textwrap

from tests.conftest import ENGINE_DIR


def test_print_in_handler_does_not_corrupt_stdout():
    script = textwrap.dedent(
        """
        import os, sys
        from app.core.stdio import protect_stdout
        out = protect_stdout()
        print("noise from a library")
        os.write(1, b"native noise\\n")
        sys.stdout.write("more noise\\n")
        out.write('{"jsonrpc":"2.0","method":"x"}\\n')
        out.flush()
        """
    )
    r = subprocess.run([sys.executable, "-c", script], cwd=ENGINE_DIR, capture_output=True, text=True, timeout=30)
    assert r.returncode == 0, r.stderr
    assert r.stdout == '{"jsonrpc":"2.0","method":"x"}\n'
    assert "noise from a library" in r.stderr
    assert "native noise" in r.stderr


def test_engine_sends_ready_notification(engine):
    # fixture asserts engine.ready was the first message
    assert engine.call("system.ping")["result"] == {"pong": True}


def test_stdin_eof_exits_cleanly(engine):
    assert engine.close() == 0


def test_shutdown_method_exits_cleanly(engine):
    reply = engine.call("system.shutdown")
    assert reply["result"] == {"ok": True}
    assert engine.proc.wait(timeout=10) == 0


def test_system_info_shape(engine):
    info = engine.call("system.info")["result"]
    assert set(info) == {
        "os",
        "cpuModel",
        "cpuThreads",
        "ramTotalBytes",
        "ramAvailableBytes",
        "gpus",
        "pythonVersion",
        "ffmpeg",
    }
    assert info["cpuThreads"] >= 1
    assert info["ramTotalBytes"] > 0
    assert info["pythonVersion"].startswith("3.12")


def test_data_dir_is_created(tmp_path):
    from tests.conftest import EngineProc

    target = tmp_path / "dir with space" / "بيانات"
    e = EngineProc(target)
    try:
        assert e.read_message()["method"] == "engine.ready"
        assert target.is_dir()
    finally:
        e.close()
