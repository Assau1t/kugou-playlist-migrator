import csv
from pathlib import Path
from src.review_importer import parse_review_selections


def _write_csv(path: Path, rows: list[dict[str, str]]) -> None:
    fieldnames = [
        "selected",
        "playlist_name",
        "kugou_raw_name",
        "status",
        "reason",
        "candidate_1",
        "candidate_1_id",
        "candidate_1_url",
        "candidate_2",
        "candidate_2_id",
        "candidate_2_url",
        "candidate_3",
        "candidate_3_id",
        "candidate_3_url",
    ]
    with path.open("w", encoding="utf-8-sig", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=fieldnames)
        w.writeheader()
        for r in rows:
            full = {k: "" for k in fieldnames}
            full.update(r)
            w.writerow(full)


def test_parse_review_selections_indices_direct_ids_skips_and_warnings(tmp_path: Path):
    csv_path = tmp_path / "qq_review_list.csv"
    _write_csv(
        csv_path,
        [
            {
                "selected": "2",
                "playlist_name": "我喜欢",
                "kugou_raw_name": "flumpool - Believers High",
                "candidate_1_id": "484204187",
                "candidate_2_id": "5535368",
            },
            {
                "selected": " 1 ",
                "playlist_name": "我喜欢",
                "kugou_raw_name": "鈴木このみ - Redo",
                "candidate_1_id": "278448888",
            },
            {
                "selected": "278448888",  # duplicate of previous song -> deduped
                "playlist_name": "我喜欢",
                "kugou_raw_name": "鈴木このみ - Redo (dup)",
            },
            {
                "selected": "99887766",  # direct song ID
                "playlist_name": "日系",
                "kugou_raw_name": "Custom Song",
            },
            {
                "selected": "",
                "playlist_name": "日系",
                "kugou_raw_name": "Skipped Empty",
            },
            {
                "selected": "skip",
                "playlist_name": "日系",
                "kugou_raw_name": "Skipped Keyword",
            },
            {
                "selected": "abc",
                "playlist_name": "日系",
                "kugou_raw_name": "Invalid Value",
            },
            {
                "selected": "3",
                "playlist_name": "日系",
                "kugou_raw_name": "Missing Candidate 3",
                "candidate_1_id": "111",
            },
        ],
    )

    selections, warnings = parse_review_selections(csv_path)
    assert selections == {
        "我喜欢": [5535368, 278448888],
        "日系": [99887766],
    }
    assert len(warnings) == 2
