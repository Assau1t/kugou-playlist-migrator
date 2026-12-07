from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Callable, Optional

KUGOU_API_REPO = "https://github.com/MakcRe/KuGouMusicApi.git"


def _resolve_npm_cmd() -> str:
    if sys.platform == "win32":
        return shutil.which("npm.cmd") or shutil.which("npm") or "npm.cmd"
    return shutil.which("npm") or "npm"


def bootstrap_vendor_services(
    project_root: Path,
    proxy: Optional[str] = None,
    runner: Callable = subprocess.run,
) -> None:
    """Clone KuGouMusicApi (if missing) and install npm dependencies for both local APIs."""
    project_root = Path(project_root)
    vendor_dir = project_root / "vendor"
    kugou_dir = vendor_dir / "KuGouMusicApi"
    netease_dir = vendor_dir / "netease-api"

    env = os.environ.copy()
    if proxy:
        env["HTTP_PROXY"] = proxy
        env["HTTPS_PROXY"] = proxy

    if not kugou_dir.exists():
        vendor_dir.mkdir(parents=True, exist_ok=True)
        git_cmd = ["git"]
        if proxy:
            git_cmd.extend(["-c", f"http.proxy={proxy}", "-c", f"https.proxy={proxy}"])
        git_cmd.extend(["clone", "--depth", "1", KUGOU_API_REPO, str(kugou_dir)])
        print(f"正在克隆 KuGouMusicApi 至 {kugou_dir} ...", flush=True)
        runner(git_cmd, check=True, env=env)
    else:
        print(f"已检测到 {kugou_dir}，跳过克隆。", flush=True)

    npm_cmd = _resolve_npm_cmd()
    for label, target_dir in (
        ("KuGouMusicApi", kugou_dir),
        ("netease-api", netease_dir),
    ):
        if not target_dir.exists():
            raise FileNotFoundError(f"缺少目录: {target_dir}")
        print(f"正在安装 {label} 的 Node.js 依赖 ({target_dir}) ...", flush=True)
        runner(
            [npm_cmd, "install", "--no-audit", "--no-fund"],
            cwd=str(target_dir),
            check=True,
            env=env,
        )

    print("本地 Node.js 依赖初始化完成！", flush=True)
