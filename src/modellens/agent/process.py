"""Disposable subprocesses. Trust the host binaries and the grading image."""

from __future__ import annotations

import contextlib
import os
import signal
import subprocess
import sys
import tempfile
import threading
import uuid
from pathlib import Path


def environment(home: Path) -> dict[str, str]:
    env = {
        k: os.environ[k]
        for k in ("PATH", "SYSTEMROOT", "WINDIR", "COMSPEC", "PATHEXT")
        if k in os.environ
    }
    for k in (
        "HOME",
        "USERPROFILE",
        "TMP",
        "TEMP",
        "TMPDIR",
        "LOCALAPPDATA",
        "APPDATA",
        "XDG_CONFIG_HOME",
        "XDG_CACHE_HOME",
        "CODEX_HOME",
        "CLAUDE_CONFIG_DIR",
    ):
        env[k] = str(home)
    env.update(
        PYTHONUTF8="1",
        PYTHONDONTWRITEBYTECODE="1",
        LANG="C.UTF-8",
        DISABLE_AUTOUPDATER="1",
        CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC="1",
    )
    return env


def execute(
    args: list[str],
    cwd: Path,
    env: dict[str, str],
    timeout: int,
    prompt: str = "",
    container: str | None = None,
    *,
    stream: bool = False,
) -> tuple[int, str]:
    # A pipe reader caps memory even if a child fills stdout. Never surface stderr.
    with tempfile.TemporaryFile() as stdin:
        stdin.write(prompt.encode())
        stdin.seek(0)
        child = subprocess.Popen(
            args,
            stdin=stdin,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT
            if not stream
            and (container or ("CODEX_API_KEY" not in env and "ANTHROPIC_API_KEY" not in env))
            else subprocess.DEVNULL,
            env=env,
            cwd=cwd,
            start_new_session=os.name != "nt",
        )
        data = bytearray()

        def drain() -> None:
            assert child.stdout
            with child.stdout as stream:
                while chunk := stream.read(16384):
                    if len(data) <= 1_048_576:
                        data.extend(chunk)

        thread = threading.Thread(target=drain, daemon=True)
        thread.start()
        try:
            child.wait(timeout)
            thread.join(1)
        except subprocess.TimeoutExpired as exc:
            raise TimeoutError("process timed out") from exc
        finally:
            if sys.platform != "win32":
                with contextlib.suppress(ProcessLookupError):
                    os.killpg(child.pid, signal.SIGKILL)
            elif child.poll() is None:
                subprocess.run(
                    ["taskkill", "/T", "/F", "/PID", str(child.pid)],
                    capture_output=True,
                    timeout=10,
                )
            if child.poll() is None:
                child.kill()
            child.wait()
            if container:
                subprocess.run(
                    [args[0], "rm", "-f", container],
                    cwd=cwd,
                    env=env,
                    capture_output=True,
                    timeout=15,
                )
        if thread.is_alive() or len(data) > 1_048_576:
            raise ValueError("unbounded subprocess output")
        return child.returncode, data.decode("utf-8", errors="replace")


def docker_args(image: str, folder: Path, argv: list[str]) -> tuple[str, list[str]]:
    name = "lens-" + uuid.uuid4().hex
    if "," in str(folder):
        raise ValueError("unsupported mount path")
    args = [
        "docker",
        "run",
        "--name",
        name,
        "--rm",
        "--pull=never",
        "--network=none",
        "--read-only",
        "--user",
        "65534:65534",
        "--cap-drop=ALL",
        "--security-opt=no-new-privileges",
        "--cpus=1",
        "--memory=512m",
        "--memory-swap=512m",
        "--pids-limit=64",
        "--ulimit",
        "fsize=8388608:8388608",
        "--ulimit",
        "nofile=256:256",
        "--ulimit",
        "core=0:0",
        "--tmpfs",
        "/tmp:rw,noexec,nosuid,nodev,size=32m",
        "--workdir",
        "/work",
        "--mount",
        f"type=bind,src={folder},dst=/work,readonly",
        "--env",
        "PYTHONDONTWRITEBYTECODE=1",
        "--entrypoint",
        argv[0],
        image,
        *argv[1:],
    ]
    return name, args
