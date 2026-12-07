import csv
from pathlib import Path
from unittest.mock import MagicMock, patch
from src.cli import build_parser, main


def test_cleanup_removes_session_files_only(tmp_path: Path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    out = tmp_path / "output"
    out.mkdir()
    kg_sess = out / ".kugou_session.json"
    ncm_sess = out / ".netease_session.json"
    qq_sess = out / ".qq_session.json"
    export = out / "kugou_export.json"
    for f in (kg_sess, ncm_sess, qq_sess, export):
        f.write_text("{}", encoding="utf-8")

    rc = main(["cleanup"])
    assert rc == 0
    assert not kg_sess.exists()
    assert not ncm_sess.exists()
    assert not qq_sess.exists()
    assert export.exists()


def test_unified_cli_parser_targets_and_defaults():
    parser = build_parser()
    ns_dry = parser.parse_args(["dry-run", "--target", "qq"])
    assert ns_dry.command == "dry-run"
    assert ns_dry.target == "qq"
    assert ns_dry.no_live_fallback is False

    ns_apply = parser.parse_args(["apply", "--target", "netease", "--no-live-fallback"])
    assert ns_apply.command == "apply"
    assert ns_apply.target == "netease"
    assert ns_apply.no_live_fallback is True

    ns_review = parser.parse_args(["apply-review", "--target", "qq"])
    assert ns_review.command == "apply-review"
    assert ns_review.target == "qq"

    ns_setup = parser.parse_args(["setup", "--proxy", "http://127.0.0.1:7897"])
    assert ns_setup.command == "setup"
    assert ns_setup.proxy == "http://127.0.0.1:7897"


def test_apply_review_qq_writes_selected_tracks_to_playlists(tmp_path: Path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    out = tmp_path / "output"
    out.mkdir()
    csv_path = out / "qq_review_list.csv"
    with csv_path.open("w", encoding="utf-8-sig", newline="") as fh:
        w = csv.DictWriter(
            fh,
            fieldnames=[
                "selected",
                "playlist_name",
                "kugou_raw_name",
                "status",
                "reason",
                "candidate_1",
                "candidate_1_id",
                "candidate_1_url",
            ],
        )
        w.writeheader()
        w.writerow(
            {
                "selected": "1",
                "playlist_name": "我喜欢",
                "kugou_raw_name": "鈴木このみ - Redo",
                "status": "needs_review",
                "reason": "artist_mismatch",
                "candidate_1": "Redo - 铃木木乃美",
                "candidate_1_id": "278448888",
                "candidate_1_url": "",
            }
        )

    mock_writer = MagicMock()
    mock_writer.has_valid_session.return_value = True
    mock_writer.ensure_target_playlist.return_value = 201
    mock_writer.write_playlist_tracks.return_value = {
        "added": 1,
        "skipped_existing": 0,
        "skipped_duplicate": 0,
    }

    with patch("src.cli.QQMusicWriter", return_value=mock_writer):
        rc = main(["apply-review", "--target", "qq"])

    assert rc == 0
    mock_writer.write_playlist_tracks.assert_called_once_with(
        201, [278448888], batch_size=30, delay_sec=1.5
    )
