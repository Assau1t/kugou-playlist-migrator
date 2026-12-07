from pathlib import Path
from src.models import (
    KugouPlaylist,
    KugouTrack,
    load_export,
    parse_kugou_track_name,
    save_export,
)


def test_parse_kugou_track_name_multi_artist_and_extra_hyphens():
    artists, song = parse_kugou_track_name("卫兰、JW - 男人信什么")
    assert artists == ["卫兰", "JW"]
    assert song == "男人信什么"

    artists2, song2 = parse_kugou_track_name("Artist A / Artist B - Song - Remix")
    assert artists2 == ["Artist A", "Artist B"]
    assert song2 == "Song - Remix"

    artists3, song3 = parse_kugou_track_name("NoSeparatorSong")
    assert artists3 == []
    assert song3 == "NoSeparatorSong"


def test_export_roundtrip(tmp_path: Path):
    pl = KugouPlaylist(
        list_id="2",
        global_collection_id="collection_3_123_2_0",
        name="我喜欢",
        is_liked=True,
        is_self_created=True,
        include=True,
        reported_count=1,
        tracks=[
            KugouTrack(
                hash="ABC",
                raw_name="郑中基 - 闭目入神",
                song_name="闭目入神",
                artists=["郑中基"],
                album="Before After",
                duration_ms=216137,
            )
        ],
    )
    out = tmp_path / "kugou_export.json"
    save_export([pl], out)
    loaded = load_export(out)
    assert loaded == [pl]
