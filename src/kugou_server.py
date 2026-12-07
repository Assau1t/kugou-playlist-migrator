from __future__ import annotations

import os
import subprocess
import time
from pathlib import Path
from typing import Optional

import requests


class LocalNodeApiServer:
    """Manages a local Node.js HTTP API subprocess bound to 127.0.0.1."""

    def __init__(
        self,
        work_dir: Path,
        entry_script: str,
        port: int,
        health_path: str = "/",
        startup_timeout: float = 20.0,
    ) -> None:
        self.work_dir = Path(work_dir)
        self.entry_script = entry_script
        self.port = port
        self.health_path = health_path
        self.startup_timeout = startup_timeout
        self._proc: Optional[subprocess.Popen] = None

    @property
    def base_url(self) -> str:
        return f"http://127.0.0.1:{self.port}"

    def start(self) -> str:
        if self._proc is not None and self._proc.poll() is None:
            return self.base_url

        env = os.environ.copy()
        env["PORT"] = str(self.port)
        env["HOST"] = "127.0.0.1"
        env["platform"] = "lite"

        self._proc = subprocess.Popen(
            ["node", self.entry_script],
            cwd=str(self.work_dir),
            env=env,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
        )

        deadline = time.time() + self.startup_timeout
        url = f"{self.base_url}{self.health_path}"
        while time.time() < deadline:
            if self._proc.poll() is not None:
                stderr_out = (self._proc.stderr.read() or b"").decode("utf-8", errors="ignore")
                raise RuntimeError(
                    f"Node API server ({self.entry_script}) exited prematurely: {stderr_out}"
                )
            try:
                resp = requests.get(url, timeout=1.0, proxies={"http": None, "https": None})
                if resp.status_code < 500:
                    return self.base_url
            except requests.RequestException:
                pass
            time.sleep(0.3)

        self.stop()
        raise TimeoutError(f"Timed out waiting for Node API server at {url}")

    def stop(self) -> None:
        if self._proc is None:
            return
        if self._proc.poll() is None:
            self._proc.terminate()
            try:
                self._proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                self._proc.kill()
        self._proc = None

    def __enter__(self) -> str:
        return self.start()

    def __exit__(self, exc_type, exc, tb) -> None:
        self.stop()


class KugouApiServer(LocalNodeApiServer):
    def __init__(self, vendor_dir: Path, port: int = 3000) -> None:
        super().__init__(
            work_dir=vendor_dir,
            entry_script="app.js",
            port=port,
            health_path="/",
        )


class NeteaseApiServer(LocalNodeApiServer):
    def __init__(self, vendor_dir: Path, port: int = 3001) -> None:
        super().__init__(
            work_dir=vendor_dir,
            entry_script="server.js",
            port=port,
            health_path="/",
        )
