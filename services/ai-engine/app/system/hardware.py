"""Hardware detection: CPU, RAM, disk and GPUs. Never raises on missing tools."""

import logging
import os
import platform
import re
import shutil
import subprocess
import sys

import psutil

from app.audio import ffmpeg

log = logging.getLogger(__name__)

_TIMEOUT = 10


def _run(cmd: list[str]) -> str | None:
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=_TIMEOUT, check=False)
    except (OSError, subprocess.SubprocessError) as e:
        log.debug("hardware probe %s failed: %s", cmd[0], e)
        return None
    if r.returncode != 0:
        return None
    return r.stdout


def _vendor(name: str) -> str:
    n = name.lower()
    if "nvidia" in n:
        return "nvidia"
    if "intel" in n:
        return "intel"
    if "amd" in n or "radeon" in n or "advanced micro devices" in n:
        return "amd"
    return "other"


def _gpu_names() -> list[str]:
    if sys.platform == "win32":
        ps = shutil.which("powershell")
        if not ps:
            return []
        out = _run(
            [
                ps,
                "-NoProfile",
                "-NonInteractive",
                "-Command",
                "Get-CimInstance Win32_VideoController | Select-Object -ExpandProperty Name",
            ]
        )
        if out is None:
            return []
        return [line.strip() for line in out.splitlines() if line.strip()]

    lspci = shutil.which("lspci")
    if not lspci:
        return []
    out = _run([lspci])
    if out is None:
        return []
    names = []
    for line in out.splitlines():
        m = re.match(r"^\S+\s+(VGA compatible controller|3D controller|Display controller):\s*(.+)$", line)
        if m:
            names.append(re.sub(r"\s*\(rev [0-9a-f]+\)$", "", m.group(2)).strip())
    return names


def detect_gpus() -> list[dict]:
    """List GPUs. A GPU is 'usable' only when a validated runtime exists (NVIDIA driver today)."""
    gpus = []
    nvidia_ok: bool | None = None
    for name in _gpu_names():
        vendor = _vendor(name)
        gpu: dict = {"name": name, "vendor": vendor, "usable": False}
        if vendor == "nvidia":
            if nvidia_ok is None:
                smi = shutil.which("nvidia-smi")
                nvidia_ok = bool(smi) and _run([smi, "--query-gpu=name", "--format=csv,noheader"]) is not None
            if nvidia_ok:
                gpu["usable"] = True
            else:
                gpu["reason"] = "nvidia driver not loaded"
        else:
            gpu["reason"] = "no validated acceleration runtime for this GPU"
        gpus.append(gpu)
    return gpus


def cpu_model() -> str:
    if sys.platform.startswith("linux"):
        try:
            with open("/proc/cpuinfo", encoding="utf-8") as f:
                for line in f:
                    if line.startswith("model name"):
                        return line.split(":", 1)[1].strip()
        except OSError:
            pass
    return platform.processor() or platform.machine() or "unknown"


def system_info() -> dict:
    mem = psutil.virtual_memory()
    return {
        "os": platform.platform(),
        "cpuModel": cpu_model(),
        "cpuThreads": os.cpu_count() or 1,
        "ramTotalBytes": int(mem.total),
        "ramAvailableBytes": int(mem.available),
        "gpus": detect_gpus(),
        "pythonVersion": platform.python_version(),
        "ffmpeg": ffmpeg.status(),
    }
