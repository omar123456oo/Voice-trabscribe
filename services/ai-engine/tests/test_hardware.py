import subprocess

from app.system import hardware


def _fake_run(outputs: dict):
    def run(cmd, **kwargs):
        key = cmd[0]
        if key not in outputs:
            raise FileNotFoundError(key)
        rc, out = outputs[key]
        return subprocess.CompletedProcess(cmd, rc, stdout=out, stderr="")

    return run


def test_detect_gpus_without_lspci_returns_empty(monkeypatch):
    monkeypatch.setattr(hardware.sys, "platform", "linux")
    monkeypatch.setattr(hardware.shutil, "which", lambda name: None)
    assert hardware.detect_gpus() == []


def test_detect_gpus_linux_nvidia_without_driver(monkeypatch):
    lspci = (
        "00:02.0 VGA compatible controller: Intel Corporation Meteor Lake-P [Intel Graphics] (rev 08)\n"
        "02:00.0 3D controller: NVIDIA Corporation GA107M [GeForce RTX 2050] (rev a1)\n"
        "00:1f.3 Audio device: Intel Corporation Meteor Lake-P HD Audio Controller\n"
    )
    monkeypatch.setattr(hardware.sys, "platform", "linux")
    monkeypatch.setattr(hardware.shutil, "which", lambda name: "/usr/bin/lspci" if name == "lspci" else None)
    monkeypatch.setattr(hardware.subprocess, "run", _fake_run({"/usr/bin/lspci": (0, lspci)}))
    gpus = hardware.detect_gpus()
    assert [g["vendor"] for g in gpus] == ["intel", "nvidia"]
    nvidia = gpus[1]
    assert "GeForce RTX 2050" in nvidia["name"]
    assert nvidia["usable"] is False
    assert nvidia["reason"] == "nvidia driver not loaded"


def test_detect_gpus_nvidia_usable_when_smi_works(monkeypatch):
    lspci = "02:00.0 3D controller: NVIDIA Corporation GA107M [GeForce RTX 2050] (rev a1)\n"
    paths = {"lspci": "/usr/bin/lspci", "nvidia-smi": "/usr/bin/nvidia-smi"}
    monkeypatch.setattr(hardware.sys, "platform", "linux")
    monkeypatch.setattr(hardware.shutil, "which", lambda name: paths.get(name))
    monkeypatch.setattr(
        hardware.subprocess,
        "run",
        _fake_run({"/usr/bin/lspci": (0, lspci), "/usr/bin/nvidia-smi": (0, "GeForce RTX 2050, 4096 MiB\n")}),
    )
    [gpu] = hardware.detect_gpus()
    assert gpu["usable"] is True
    assert "reason" not in gpu


def test_detect_gpus_parses_windows_cim_output(monkeypatch):
    out = "Intel(R) Arc(TM) Graphics\r\nNVIDIA GeForce RTX 2050\r\n\r\n"
    monkeypatch.setattr(hardware.sys, "platform", "win32")
    monkeypatch.setattr(hardware.shutil, "which", lambda name: "powershell.exe" if name == "powershell" else None)
    monkeypatch.setattr(hardware.subprocess, "run", _fake_run({"powershell.exe": (0, out)}))
    gpus = hardware.detect_gpus()
    assert [g["name"] for g in gpus] == ["Intel(R) Arc(TM) Graphics", "NVIDIA GeForce RTX 2050"]
    assert [g["vendor"] for g in gpus] == ["intel", "nvidia"]


def test_detect_gpus_tool_failure_returns_empty(monkeypatch):
    monkeypatch.setattr(hardware.sys, "platform", "linux")
    monkeypatch.setattr(hardware.shutil, "which", lambda name: "/usr/bin/lspci")
    monkeypatch.setattr(hardware.subprocess, "run", _fake_run({"/usr/bin/lspci": (1, "")}))
    assert hardware.detect_gpus() == []
