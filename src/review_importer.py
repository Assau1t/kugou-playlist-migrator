from __future__ import annotations

import csv
from pathlib import Path

_SKIP_TOKENS = {"", "0", "skip", "no", "n", "-"}


def parse_review_selections(csv_path: Path) -> tuple[dict[str, list[int]], list[str]]:
    """Parse a user-edited review CSV and return (playlist_name -> [song_ids], warnings).

    Supported values in the `selected` column:
    - "1" / "2" / "3": pick the corresponding `candidate_1_id` / `candidate_2_id` / `candidate_3_id`.
    - Any positive integer > 3 (e.g. "5535368"): directly use it as target platform Song ID.
    - Blank / "0" / "skip": ignore row.
    """
    csv_path = Path(csv_path)
    selections: dict[str, list[int]] = {}
    seen_per_playlist: dict[str, set[int]] = {}
    warnings: list[str] = []

    with csv_path.open("r", encoding="utf-8-sig", newline="") as fh:
        reader = csv.DictReader(fh)
        for line_no, row in enumerate(reader, start=2):
            raw_sel = (row.get("selected") or "").strip()
            if raw_sel.lower() in _SKIP_TOKENS:
                continue

            pl_name = (row.get("playlist_name") or "").strip()
            raw_song = (row.get("kugou_raw_name") or "").strip()
            if not pl_name:
                warnings.append(f"第 {line_no} 行缺少 playlist_name，已跳过。")
                continue

            song_id: int | None = None
            if raw_sel in ("1", "2", "3"):
                cand_id_str = (row.get(f"candidate_{raw_sel}_id") or "").strip()
                if cand_id_str.isdigit() and int(cand_id_str) > 0:
                    song_id = int(cand_id_str)
                else:
                    warnings.append(
                        f"第 {line_no} 行（{raw_song}）选择了候选 {raw_sel}，但 candidate_{raw_sel}_id 为空，已跳过。"
                    )
                    continue
            elif raw_sel.isdigit() and int(raw_sel) > 0:
                song_id = int(raw_sel)
            else:
                warnings.append(
                    f"第 {line_no} 行（{raw_song}）selected 值 {raw_sel!r} 无效（请填 1/2/3 或正整数 Song ID），已跳过。"
                )
                continue

            seen = seen_per_playlist.setdefault(pl_name, set())
            if song_id not in seen:
                seen.add(song_id)
                selections.setdefault(pl_name, []).append(song_id)

    return selections, warnings
