from pathlib import Path
from unittest.mock import AsyncMock, MagicMock
from src.models import KugouPlaylist
from src.qq_writer import QQMusicWriter, _QQMusicApiAdapter, parse_qq_cookie


def test_parse_qq_cookie_handles_o_prefix_and_key_aliases():
    parsed = parse_qq_cookie(
        "pgv_pvid=123; uin=o0123456789; qm_keyst=EXAMPLE_KEY_123; euin=xxx"
    )
    assert parsed["musicid"] == "123456789"
    assert parsed["musickey"] == "EXAMPLE_KEY_123"


def test_qq_writer_ensure_playlist_and_dedup_batches(tmp_path: Path):
    mock_api = MagicMock()
    mock_api.get_created_playlists.return_value = [
        {"dirid": 201, "diss_name": "我喜欢", "tid": 8888},
        {"dirid": 15, "diss_name": "Eason", "tid": 9999},
    ]
    mock_api.create_playlist.return_value = 22
    mock_api.get_playlist_song_ids.return_value = {10, 20}

    writer = QQMusicWriter(tmp_path / ".qq.json", api=mock_api)
    assert (
        writer.ensure_target_playlist(
            KugouPlaylist("2", "gc1", "我喜欢", True, True, True, 0, [])
        )
        == 201
    )
    assert (
        writer.ensure_target_playlist(
            KugouPlaylist("3", "gc2", "Eason", False, True, True, 0, [])
        )
        == 15
    )
    assert (
        writer.ensure_target_playlist(
            KugouPlaylist("4", "gc3", "习惯", False, True, True, 0, [])
        )
        == 22
    )

    stats = writer.write_playlist_tracks(
        201, [10, 30, 40, 30, 50, 20], batch_size=2, delay_sec=0
    )
    assert stats == {"added": 3, "skipped_existing": 2, "skipped_duplicate": 1}
    assert len(mock_api.add_songs.call_args_list) == 2


def test_qq_adapter_parses_v09_playlists_and_songs_fields():
    adapter = _QQMusicApiAdapter()
    adapter.cred_data = {"musicid": "123456", "musickey": "EXAMPLE_KEY_123"}

    mock_client = MagicMock()
    pl_resp = MagicMock()
    pl_resp.model_dump.return_value = {
        "total": 2,
        "playlists": [
            {"id": 888888, "dirid": 201, "title": "我喜欢"},
            {"id": 999999, "dirid": 11, "title": "粤语精选"},
        ],
    }
    detail_resp = MagicMock()
    detail_resp.model_dump.return_value = {
        "code": 0,
        "songs": [{"id": 1001}, {"id": 1002}],
        "hasmore": False,
    }
    mock_client.user.get_created_songlist = AsyncMock(return_value=pl_resp)
    mock_client.songlist.get_detail = AsyncMock(return_value=detail_resp)
    mock_client.close = AsyncMock()
    adapter._ensure_client = MagicMock(return_value=mock_client)

    try:
        pls = adapter.get_created_playlists()
        assert pls == [
            {"dirid": 201, "tid": 888888, "diss_name": "我喜欢"},
            {"dirid": 11, "tid": 999999, "diss_name": "粤语精选"},
        ]
        existing_ids = adapter.get_playlist_song_ids(11)
        assert existing_ids == {1001, 1002}
    finally:
        adapter.close()
