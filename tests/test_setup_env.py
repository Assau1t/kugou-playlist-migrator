from pathlib import Path
from unittest.mock import MagicMock
from src.setup_env import bootstrap_vendor_services


def test_bootstrap_clones_kugou_and_installs_both_npm_services(tmp_path: Path):
    netease_dir = tmp_path / "vendor" / "netease-api"
    netease_dir.mkdir(parents=True)
    (netease_dir / "package.json").write_text("{}", encoding="utf-8")

    runner = MagicMock()

    def _fake_run(cmd, **kwargs):
        # Simulate git clone creating vendor/KuGouMusicApi directory
        if cmd and cmd[0] == "git":
            (tmp_path / "vendor" / "KuGouMusicApi").mkdir(parents=True, exist_ok=True)
        m = MagicMock()
        m.returncode = 0
        return m

    runner.side_effect = _fake_run

    bootstrap_vendor_services(tmp_path, proxy="http://127.0.0.1:7897", runner=runner)

    cmds = [call.args[0] for call in runner.call_args_list]
    assert any(c[0] == "git" and "http.proxy=http://127.0.0.1:7897" in " ".join(c) for c in cmds)
    npm_calls = [call for call in runner.call_args_list if "npm" in call.args[0][0].lower()]
    assert len(npm_calls) == 2
    for c in npm_calls:
        assert c.kwargs["env"]["HTTP_PROXY"] == "http://127.0.0.1:7897"
        assert c.kwargs["env"]["HTTPS_PROXY"] == "http://127.0.0.1:7897"


def test_bootstrap_skips_git_clone_when_kugou_already_exists(tmp_path: Path):
    (tmp_path / "vendor" / "KuGouMusicApi").mkdir(parents=True)
    (tmp_path / "vendor" / "netease-api").mkdir(parents=True)

    runner = MagicMock()
    bootstrap_vendor_services(tmp_path, runner=runner)

    cmds = [call.args[0] for call in runner.call_args_list]
    assert not any(c[0] == "git" for c in cmds)
    assert len(cmds) == 2
