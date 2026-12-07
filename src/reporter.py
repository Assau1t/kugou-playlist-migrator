from __future__ import annotations

import csv
from pathlib import Path

from src.models import KugouPlaylist, MatchResult, NeteaseCandidate


def _song_url(cand: NeteaseCandidate, platform: str = "netease") -> str:
    if platform == "qq":
        if cand.song_mid:
            return f"https://y.qq.com/n/ryqq/songDetail/{cand.song_mid}"
        return ""
    return f"https://music.163.com/#/song?id={cand.song_id}"


def _format_candidate_short(cand: NeteaseCandidate) -> str:
    artists = " / ".join(cand.artists) if cand.artists else "未知歌手"
    tag = " [无版权]" if cand.st < 0 else (" [VIP]" if cand.fee == 1 else "")
    return f"{cand.name} - {artists} ({cand.score:.0f}分{tag})"


def generate_reports(
    results_by_playlist: list[tuple[KugouPlaylist, list[MatchResult]]],
    output_dir: Path,
    *,
    platform: str = "netease",
    md_filename: str = "migration_report.md",
    csv_filename: str = "review_list.csv",
) -> tuple[Path, Path]:
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    md_path = output_dir / md_filename
    csv_path = output_dir / csv_filename

    platform_title = "QQ 音乐" if platform == "qq" else "网易云音乐"
    liked_label = "我喜欢" if platform == "qq" else "我喜欢的音乐"

    md_lines: list[str] = [
        f"# 酷狗音乐 → {platform_title} 迁移匹配报告",
        "",
        "## 总览",
        "",
        "| 歌单 | 目标 | 自动匹配 / 总数 | 匹配率 | 待人工确认 | 未找到 |",
        "|---|---|---:|---:|---:|---:|",
    ]

    csv_rows: list[dict[str, str]] = []
    detail_sections: list[str] = []

    for pl, results in results_by_playlist:
        total = len(results)
        auto_cnt = sum(1 for r in results if r.status == "auto_match")
        review_cnt = sum(1 for r in results if r.status == "needs_review")
        not_found_cnt = sum(1 for r in results if r.status == "not_found")
        rate = (auto_cnt / total * 100.0) if total > 0 else 0.0
        target_label = liked_label if pl.is_liked else pl.name
        md_lines.append(
            f"| {pl.name} | {target_label} | {auto_cnt} / {total} | {rate:.1f}% | {review_cnt} | {not_found_cnt} |"
        )

        review_items = [r for r in results if r.status != "auto_match"]
        if review_items:
            detail_sections.append(f"\n## 待人工确认：{pl.name}（{len(review_items)} 首）\n")
            detail_sections.append(f"| 酷狗原曲 | 状态 | 原因 | {platform_title}候选 |")
            detail_sections.append("|---|---|---|---|")

            for r in review_items:
                top_reason = r.candidates[0].reason if r.candidates else "未搜到结果"
                cand_md_parts: list[str] = []
                row = {
                    "selected": "",
                    "playlist_name": pl.name,
                    "kugou_raw_name": r.kugou_track.raw_name,
                    "status": r.status,
                    "reason": top_reason,
                    "candidate_1": "",
                    "candidate_1_id": "",
                    "candidate_1_url": "",
                    "candidate_2": "",
                    "candidate_2_id": "",
                    "candidate_2_url": "",
                    "candidate_3": "",
                    "candidate_3_id": "",
                    "candidate_3_url": "",
                }
                for idx, c in enumerate(r.candidates[:3], start=1):
                    url = _song_url(c, platform=platform)
                    label = _format_candidate_short(c)
                    if url:
                        cand_md_parts.append(f"[{label}]({url})")
                    else:
                        cand_md_parts.append(f"{label} (ID: {c.song_id})")
                    row[f"candidate_{idx}"] = label
                    row[f"candidate_{idx}_id"] = str(c.song_id)
                    row[f"candidate_{idx}_url"] = url

                csv_rows.append(row)
                safe_raw = r.kugou_track.raw_name.replace("|", "\\|")
                cands_cell = "<br>".join(cand_md_parts) if cand_md_parts else "无"
                detail_sections.append(
                    f"| {safe_raw} | {r.status} | {top_reason} | {cands_cell} |"
                )

    md_lines.extend(detail_sections)
    md_path.write_text("\n".join(md_lines) + "\n", encoding="utf-8")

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
    with csv_path.open("w", encoding="utf-8-sig", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(csv_rows)

    return md_path, csv_path
