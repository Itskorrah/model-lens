"""Execute a script against a temporary, loopback-only llama.cpp test process.

Keep this helper outside the library. The operator supplies a trusted binary and GGUF.
The process is stopped even if the experiment fails. No downloads, API keys or tools.
"""

from __future__ import annotations

import argparse
import http.client
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path


def run(binary: Path, model: Path, script: list[str]) -> None:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    args = [
        str(binary.resolve(strict=True)),
        "--model",
        str(model.resolve(strict=True)),
        "--host",
        "127.0.0.1",
        "--port",
        str(port),
        "--offline",
        "--no-webui",
        "--no-agent",
        "--parallel",
        "1",
        "--threads",
        "6",
        "--ctx-size",
        "2048",
        "--alias",
        "qwen-local",
        "--jinja",
    ]
    with (
        tempfile.TemporaryFile() as log,
        subprocess.Popen(args, stdin=subprocess.DEVNULL, stdout=log, stderr=log) as server,
    ):
        try:
            for _ in range(120):
                if server.poll() is not None:
                    log.seek(0)
                    raise RuntimeError(log.read().decode(errors="replace")[-1500:])
                client = http.client.HTTPConnection("127.0.0.1", port, timeout=1)
                try:
                    client.request("GET", "/health")
                    if client.getresponse().status == 200:
                        break
                except (OSError, http.client.HTTPException):
                    pass
                finally:
                    client.close()
                time.sleep(0.25)
            else:
                raise TimeoutError("Model server did not become ready")
            url = f"http://127.0.0.1:{port}/v1/chat/completions"
            subprocess.run([sys.executable, *script, "--endpoint", url], check=True, timeout=1800)
        finally:
            if server.poll() is None:
                server.terminate()
                try:
                    server.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    server.kill()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary", type=Path)
    parser.add_argument("model", type=Path)
    parser.add_argument("script", nargs=argparse.REMAINDER)
    options = parser.parse_args()
    if not options.script:
        parser.error("supply an experiment script which accepts --endpoint")
    run(options.binary, options.model, options.script)
