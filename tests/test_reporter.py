import csv
from pathlib import Path
from src.models import KugouPlaylist, KugouTrack, MatchResult, NeteaseCandidate
from src.reporter import generate_reports


def test_generate_reports_writes_md_and_csv_with_selected_and_ids(tmp_path: Path):
    t1 = KugouTrack("H1", "郑中基 - 闭目入神", "闭目入神", ["郑中基"], "", 216000)
    t2 = KugouTrack("H2", "未知歌手 - 冷门歌", "冷门歌", ["未知歌手"], "", 200000)
    pl = KugouPlaylist("2", "gc_1", "我喜欢", True, True, True, 2, [t1, t2])
    r1 = MatchResult(
        t1,
        "auto_match",
        NeteaseCandidate(100, "闭目入神", ["郑中基"], "", 216000, 1, 0, 98.0, "exact"),
        [],
    )
    r2 = MatchResult(
        t2,
        "needs_review",
        None,
        [
            NeteaseCandidate(
                200, "冷门歌(Live)", ["未知歌手"], "", 210000, 0, -200, 55.0, "no_copyright"
            )
        ],
    )

    md_path, csv_path = generate_reports([(pl, [r1, r2])], tmp_path)
    md = md_path.read_text(encoding="utf-8")
    assert "我喜欢" in md and "1 / 2" in md
    assert "https://music.163.com/#/song?id=200" in md

    with csv_path.open("r", encoding="utf-8-sig", newline="") as fh:
        rows = list(csv.DictReader(fh))
    assert len(rows) == 1
    assert rows[0]["selected"] == ""
    assert rows[0]["candidate_1_id"] == "200"
    assert rows[0]["candidate_1_url"] == "https://music.163.com/#/song?id=200"


def test_generate_reports_qq_platform_links_and_no_netease_fallback(tmp_path: Path):
    t1 = KugouTrack("H1", "周杰伦 - 晴天", "晴天", ["周杰伦"], "", 269000)
    t2 = KugouTrack("H2", "歌手B - 缺MID歌", "缺MID歌", ["歌手B"], "", 210000)
    pl = KugouPlaylist("2", "gc_1", "我喜欢", True, True, True, 2, [t1, t2])
    r1 = MatchResult(
        t1,
        "needs_review",
        None,
        [
            NeteaseCandidate(
                101,
                "晴天(Live)",
                ["周杰伦"],
                "",
                275000,
                1,
                0,
                75.0,
                "unwanted_ver=live",
                song_mid="0039MnYb0qxYhV",
            )
        ],
    )
    r2 = MatchResult(
        t2,
        "needs_review",
        None,
        [
            NeteaseCandidate(
                202,
                "缺MID歌",
                ["歌手B"],
                "",
                210000,
                0,
                0,
                65.0,
                "artist_mismatch",
                song_mid="",
            )
        ],
    )

    md_path, csv_path = generate_reports(
        [(pl, [r1, r2])],
        tmp_path,
        platform="qq",
        md_filename="qq_migration_report.md",
        csv_filename="qq_review_list.csv",
    )
    md = md_path.read_text(encoding="utf-8")
    assert md_path.name == "qq_migration_report.md"
    assert csv_path.name == "qq_review_list.csv"
    assert "https://y.qq.com/n/ryqq/songDetail/0039MnYb0qxYhV" in md
    assert "music.163.com" not in md
    assert "202" in md
