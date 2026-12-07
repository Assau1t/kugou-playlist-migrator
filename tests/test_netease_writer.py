from pathlib import Path
from unittest.mock import MagicMock
from src.models import KugouPlaylist
from src.netease_writer import NeteaseWriter


def test_write_playlist_tracks_deduplicates_and_batches_in_order(tmp_path: Path):
    mock_api = MagicMock()
    mock_api.get_playlist_track_ids.return_value = {10, 20}
    writer = NeteaseWriter(tmp_path / ".ncm.json", api=mock_api)

    stats = writer.write_playlist_tracks(999, [10, 30, 40, 30, 50, 20], batch_size=2, delay_sec=0)
    assert stats == {"added": 3, "skipped_existing": 2, "skipped_duplicate": 1}
    added_flat = [tid for call in mock_api.add_tracks.call_args_list for tid in call.args[1]]
    assert set(added_flat) == {30, 40, 50}
    assert len(mock_api.add_tracks.call_args_list) == 2


def test_ensure_target_playlist_picks_liked_or_reuses_or_creates(tmp_path: Path):
    mock_api = MagicMock()
    mock_api.get_user_playlists.return_value = [
        {"id": 111, "name": "xxx喜欢的音乐", "specialType": 5},
        {"id": 222, "name": "粤语精选", "specialType": 0},
    ]
    mock_api.create_playlist.return_value = 333
    writer = NeteaseWriter(tmp_path / ".ncm.json", api=mock_api)

    p_liked = KugouPlaylist("2", "gc1", "我喜欢", True, True, True, 0, [])
    p_exist = KugouPlaylist("3", "gc2", "粤语精选", False, True, True, 0, [])
    p_new = KugouPlaylist("4", "gc3", "运动歌单", False, True, True, 0, [])

    assert writer.ensure_target_playlist(p_liked) == 111
    assert writer.ensure_target_playlist(p_exist) == 222
    assert writer.ensure_target_playlist(p_new) == 333
    mock_api.create_playlist.assert_called_once_with("运动歌单")
