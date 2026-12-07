from pathlib import Path
from unittest.mock import MagicMock
from src.kugou_client import KugouClient


def test_fetch_playlist_tracks_paginates_to_last_partial_page(tmp_path: Path):
    mock_http = MagicMock()
    page1 = {
        "status": 1,
        "data": {
            "count": 3,
            "songs": [
                {
                    "hash": "H1",
                    "name": "郑中基 - 闭目入神",
                    "timelen": 216000,
                    "albuminfo": {"name": "Before After"},
                },
                {
                    "hash": "H2",
                    "name": "卫兰、JW - 男人信什么",
                    "timelen": 238000,
                    "albuminfo": {"name": "Tuesday"},
                },
            ],
        },
    }
    page2 = {
        "status": 1,
        "data": {
            "count": 3,
            "songs": [
                {
                    "hash": "H3",
                    "name": "孙燕姿 - 开始懂了",
                    "timelen": 271000,
                    "albuminfo": {"name": "我要的幸福"},
                },
            ],
        },
    }
    resp1, resp2 = MagicMock(), MagicMock()
    resp1.json.return_value = page1
    resp2.json.return_value = page2
    mock_http.get.side_effect = [resp1, resp2]

    client = KugouClient("http://127.0.0.1:3000", tmp_path / ".kg.json", http_session=mock_http)
    tracks = client.fetch_playlist_tracks("collection_3_1_2_0", page_size=2)
    assert len(tracks) == 3
    assert tracks[1].artists == ["卫兰", "JW"]
    assert tracks[2].song_name == "开始懂了"
    assert mock_http.get.call_count == 2


def test_fetch_all_playlists_marks_liked_self_and_collected(tmp_path: Path):
    mock_http = MagicMock()
    pl_resp = MagicMock()
    pl_resp.json.return_value = {
        "status": 1,
        "data": {
            "userid": 100,
            "info": [
                {
                    "listid": 2,
                    "global_collection_id": "gc_liked",
                    "name": "我喜欢",
                    "list_create_userid": 100,
                    "count": 1,
                },
                {
                    "listid": 5,
                    "global_collection_id": "gc_own",
                    "name": "粤语精选",
                    "list_create_userid": 100,
                    "count": 1,
                },
                {
                    "listid": 9,
                    "global_collection_id": "gc_other",
                    "name": "别人歌单",
                    "list_create_userid": 999,
                    "count": 10,
                },
            ],
        },
    }
    tr_resp = MagicMock()
    tr_resp.json.return_value = {
        "status": 1,
        "data": {
            "count": 1,
            "songs": [{"hash": "H1", "name": "王菲 - 暧昧", "timelen": 280000}],
        },
    }
    mock_http.get.side_effect = [pl_resp, tr_resp, tr_resp]

    client = KugouClient("http://127.0.0.1:3000", tmp_path / ".kg.json", http_session=mock_http)
    client.userid = 100
    playlists = client.fetch_all_playlists()
    by_name = {p.name: p for p in playlists}
    assert by_name["我喜欢"].is_liked is True and by_name["我喜欢"].include is True
    assert by_name["粤语精选"].is_self_created is True and by_name["粤语精选"].include is True
    assert by_name["别人歌单"].is_self_created is False and by_name["别人歌单"].include is False
    assert len(by_name["别人歌单"].tracks) == 0
