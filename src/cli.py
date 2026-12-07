from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Optional

from src.kugou_client import KugouClient
from src.kugou_server import KugouApiServer, NeteaseApiServer
from src.matcher import NeteaseMatcher
from src.models import KugouPlaylist, MatchResult, load_export, save_export
from src.netease_writer import NeteaseWriter
from src.qq_matcher import QQSearchSession
from src.qq_writer import QQMusicWriter
from src.reporter import generate_reports
from src.review_importer import parse_review_selections
from src.setup_env import bootstrap_vendor_services


def _project_paths() -> dict[str, Path]:
    cwd = Path.cwd()
    output = cwd / "output"
    return {
        "root": cwd,
        "vendor_kugou": cwd / "vendor" / "KuGouMusicApi",
        "vendor_netease": cwd / "vendor" / "netease-api",
        "output": output,
        "kugou_session": output / ".kugou_session.json",
        "netease_session": output / ".netease_session.json",
        "qq_session": output / ".qq_session.json",
        "kugou_export": output / "kugou_export.json",
        "netease_match_cache": output / "netease_match_cache.json",
        "qq_match_cache": output / "qq_match_cache.json",
        "kugou_qr": output / "kugou_qr.png",
        "netease_qr": output / "netease_qr.png",
    }


def _cmd_setup(args: argparse.Namespace) -> int:
    paths = _project_paths()
    bootstrap_vendor_services(paths["root"], proxy=args.proxy)
    return 0


def _cmd_fetch_kugou(args: argparse.Namespace) -> int:
    paths = _project_paths()
    if not paths["vendor_kugou"].exists():
        print("未检测到 vendor/KuGouMusicApi，请先运行: python -m src.cli setup", file=sys.stderr)
        return 1

    with KugouApiServer(paths["vendor_kugou"], port=3000) as base_url:
        client = KugouClient(base_url, paths["kugou_session"])
        if not client.has_valid_session() or args.relogin:
            client.login_qr(paths["kugou_qr"])
        else:
            print(f"复用本地酷狗会话（用户 ID: {client.userid}）...")

        print("正在拉取酷狗账号歌单及曲目列表...")
        playlists = client.fetch_all_playlists(include_collected=args.include_collected)
        save_export(playlists, paths["kugou_export"])

    print(f"\n酷狗歌单导出完成，已保存至: {paths['kugou_export']}")
    print("-" * 60)
    for pl in playlists:
        tag = "我喜欢" if pl.is_liked else ("自建" if pl.is_self_created else "收藏")
        status = "已抓取" if pl.include else "已跳过(收藏)"
        print(
            f"[{tag}] {pl.name:<24} | 酷狗标注: {pl.reported_count:>4} 首 | 实际抓取: {len(pl.tracks):>4} 首 | {status}"
        )
    print("-" * 60)
    return 0


def _load_target_playlists(export_path: Path, only: Optional[str]) -> Optional[list[KugouPlaylist]]:
    if not export_path.exists():
        print(f"未找到酷狗导出文件: {export_path}，请先运行 fetch-kugou。", file=sys.stderr)
        return None
    playlists = [p for p in load_export(export_path) if p.include and p.tracks]
    if only:
        playlists = [p for p in playlists if p.name == only]
    return playlists


def _run_matching_loop(
    playlists: list[KugouPlaylist], matcher: NeteaseMatcher, platform_label: str
) -> list[tuple[KugouPlaylist, list[MatchResult]]]:
    results_by_playlist: list[tuple[KugouPlaylist, list[MatchResult]]] = []
    try:
        for pl in playlists:
            total = len(pl.tracks)
            print(f"\n正在匹配 {platform_label} 歌单「{pl.name}」（共 {total} 首）...", flush=True)
            pl_results: list[MatchResult] = []
            for idx, track in enumerate(pl.tracks, start=1):
                res = matcher.match_track(track)
                pl_results.append(res)
                if idx % 25 == 0 or idx == total:
                    matcher.save_cache()
                    auto_so_far = sum(1 for r in pl_results if r.status == "auto_match")
                    print(f"  进度: [{idx}/{total}] 自动匹配: {auto_so_far}", flush=True)
            results_by_playlist.append((pl, pl_results))
    finally:
        matcher.save_cache()
    return results_by_playlist


def _cmd_dry_run(args: argparse.Namespace) -> int:
    paths = _project_paths()
    playlists = _load_target_playlists(paths["kugou_export"], args.only)
    if playlists is None:
        return 1
    if not playlists:
        print("没有需要匹配的歌单。")
        return 0

    allow_live = not args.no_live_fallback
    if args.target == "netease":
        with NeteaseApiServer(paths["vendor_netease"], port=3001) as base_url:
            matcher = NeteaseMatcher(
                paths["netease_match_cache"],
                netease_base_url=base_url,
                allow_live_fallback=allow_live,
            )
            results = _run_matching_loop(playlists, matcher, "网易云音乐")
        md_path, csv_path = generate_reports(
            results,
            paths["output"],
            platform="netease",
            md_filename="netease_migration_report.md",
            csv_filename="netease_review_list.csv",
        )
    else:
        cred_data: dict[str, str] = {}
        if args.cookie:
            writer = QQMusicWriter(paths["qq_session"])
            try:
                cred_data = writer.login_with_cookie(args.cookie)
            finally:
                writer.close()
        elif paths["qq_session"].exists():
            try:
                cred_data = json.loads(paths["qq_session"].read_text(encoding="utf-8"))
            except Exception:
                cred_data = {}

        with QQSearchSession(delay_sec=0.35, cred_data=cred_data) as qq_search:
            matcher = NeteaseMatcher(
                paths["qq_match_cache"],
                search_fn=qq_search,
                allow_live_fallback=allow_live,
            )
            results = _run_matching_loop(playlists, matcher, "QQ 音乐")
        md_path, csv_path = generate_reports(
            results,
            paths["output"],
            platform="qq",
            md_filename="qq_migration_report.md",
            csv_filename="qq_review_list.csv",
        )

    print(f"\n预演完成！报告已生成：\n  Markdown: {md_path}\n  CSV 清单: {csv_path}")
    return 0


def _authenticate_netease(writer: NeteaseWriter, args: argparse.Namespace, qr_path: Path) -> None:
    if args.cookie:
        writer.login_with_cookie(args.cookie)
    elif getattr(args, "phone", None) and getattr(args, "captcha", None):
        writer.login_sms(args.phone, args.captcha)
    elif not writer.has_valid_session() or getattr(args, "relogin", False):
        writer.login_qr(qr_path)
    else:
        print("复用本地网易云会话...")


def _authenticate_qq(writer: QQMusicWriter, args: argparse.Namespace) -> bool:
    if args.cookie:
        writer.login_with_cookie(args.cookie)
        return True
    if writer.has_valid_session():
        print("复用本地 QQ 音乐会话...")
        return True
    print(
        "未检测到有效 QQ 音乐会话，请通过 --cookie 传入从 y.qq.com 复制的 Cookie（至少含 uin 与 qm_keyst）。",
        file=sys.stderr,
    )
    return False


def _cmd_apply(args: argparse.Namespace) -> int:
    paths = _project_paths()
    playlists = _load_target_playlists(paths["kugou_export"], args.only)
    if playlists is None:
        return 1
    if not playlists:
        print("没有需要写入的歌单。")
        return 0

    allow_live = not args.no_live_fallback
    if args.target == "netease":
        with NeteaseApiServer(paths["vendor_netease"], port=3001) as base_url:
            matcher = NeteaseMatcher(
                paths["netease_match_cache"],
                netease_base_url=base_url,
                allow_live_fallback=allow_live,
            )
            writer = NeteaseWriter(paths["netease_session"], base_url=base_url)
            _authenticate_netease(writer, args, paths["netease_qr"])

            for pl in playlists:
                track_ids = [
                    res.best.song_id
                    for track in pl.tracks
                    if (res := matcher.match_track(track)).status == "auto_match"
                    and res.best is not None
                ]
                matcher.save_cache()
                target_id = writer.ensure_target_playlist(pl)
                target_label = "我喜欢的音乐" if pl.is_liked else pl.name
                print(
                    f"\n正在写入网易云「{target_label}」(ID: {target_id})，待写入 {len(track_ids)} 首...",
                    flush=True,
                )
                stats = writer.write_playlist_tracks(target_id, track_ids, batch_size=50, delay_sec=1.0)
                print(
                    f"  完成！新增: {stats['added']} 首，跳过已存在: {stats['skipped_existing']} 首，跳过重复: {stats['skipped_duplicate']} 首",
                    flush=True,
                )
    else:
        writer = QQMusicWriter(paths["qq_session"])
        try:
            if not _authenticate_qq(writer, args):
                return 1
            with QQSearchSession(
                delay_sec=0.35, cred_data=getattr(writer.api, "cred_data", {})
            ) as qq_search:
                matcher = NeteaseMatcher(
                    paths["qq_match_cache"],
                    search_fn=qq_search,
                    allow_live_fallback=allow_live,
                )
                for pl in playlists:
                    song_ids = [
                        res.best.song_id
                        for track in pl.tracks
                        if (res := matcher.match_track(track)).status == "auto_match"
                        and res.best is not None
                    ]
                    matcher.save_cache()
                    dirid = writer.ensure_target_playlist(pl)
                    target_label = "我喜欢" if pl.is_liked else pl.name
                    print(
                        f"\n正在写入 QQ 音乐「{target_label}」(dirid: {dirid})，待写入 {len(song_ids)} 首...",
                        flush=True,
                    )
                    stats = writer.write_playlist_tracks(dirid, song_ids, batch_size=30, delay_sec=1.5)
                    print(
                        f"  完成！新增: {stats['added']} 首，跳过已存在: {stats['skipped_existing']} 首，跳过重复: {stats['skipped_duplicate']} 首",
                        flush=True,
                    )
        finally:
            writer.close()

    print("\n迁移写入完成！完成后可运行 `python -m src.cli cleanup` 清理本地会话。")
    return 0


def _cmd_apply_review(args: argparse.Namespace) -> int:
    paths = _project_paths()
    default_csv = (
        paths["output"] / "netease_review_list.csv"
        if args.target == "netease"
        else paths["output"] / "qq_review_list.csv"
    )
    csv_path = Path(args.csv) if args.csv else default_csv
    if not csv_path.exists():
        print(f"未找到审核清单 CSV: {csv_path}，请先运行 dry-run。", file=sys.stderr)
        return 1

    selections, warnings = parse_review_selections(csv_path)
    for w in warnings:
        print(f"[警告] {w}", file=sys.stderr)
    if not selections:
        print("CSV 的 selected 列未勾选任何曲目，无需补录。")
        return 0

    if args.target == "netease":
        with NeteaseApiServer(paths["vendor_netease"], port=3001) as base_url:
            writer = NeteaseWriter(paths["netease_session"], base_url=base_url)
            _authenticate_netease(writer, args, paths["netease_qr"])
            for pl_name, song_ids in selections.items():
                pl = KugouPlaylist(
                    list_id="2" if pl_name == "我喜欢" else "0",
                    global_collection_id="",
                    name=pl_name,
                    is_liked=(pl_name == "我喜欢"),
                    is_self_created=True,
                    include=True,
                    reported_count=len(song_ids),
                )
                target_id = writer.ensure_target_playlist(pl)
                stats = writer.write_playlist_tracks(target_id, song_ids, batch_size=50, delay_sec=1.0)
                print(
                    f"补录网易云「{pl_name}」(ID: {target_id}) 完成: 新增 {stats['added']}，跳过已存在 {stats['skipped_existing']}",
                    flush=True,
                )
    else:
        writer = QQMusicWriter(paths["qq_session"])
        try:
            if not _authenticate_qq(writer, args):
                return 1
            for pl_name, song_ids in selections.items():
                pl = KugouPlaylist(
                    list_id="2" if pl_name == "我喜欢" else "0",
                    global_collection_id="",
                    name=pl_name,
                    is_liked=(pl_name == "我喜欢"),
                    is_self_created=True,
                    include=True,
                    reported_count=len(song_ids),
                )
                dirid = writer.ensure_target_playlist(pl)
                stats = writer.write_playlist_tracks(dirid, song_ids, batch_size=30, delay_sec=1.5)
                print(
                    f"补录 QQ 音乐「{pl_name}」(dirid: {dirid}) 完成: 新增 {stats['added']}，跳过已存在 {stats['skipped_existing']}",
                    flush=True,
                )
        finally:
            writer.close()

    print("\n人工确认曲目补录完成！")
    return 0


def _cmd_send_sms(args: argparse.Namespace) -> int:
    paths = _project_paths()
    with NeteaseApiServer(paths["vendor_netease"], port=3001) as base_url:
        writer = NeteaseWriter(paths["netease_session"], base_url=base_url)
        writer.send_sms_captcha(args.phone, args.country_code)
    print(f"已向手机号 {args.phone} 发送网易云短信验证码，请查收。")
    return 0


def _cmd_cleanup(_args: argparse.Namespace) -> int:
    paths = _project_paths()
    removed = 0
    for key in ("kugou_session", "netease_session", "qq_session", "kugou_qr", "netease_qr"):
        p = paths[key]
        if p.exists():
            p.unlink()
            removed += 1
            print(f"已删除: {p}")
    if removed == 0:
        print("没有需要清理的本地会话或二维码文件。")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="kugou-playlist-migrator",
        description="酷狗音乐 → 网易云音乐 / QQ 音乐歌单自动化迁移工具",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_setup = sub.add_parser("setup", help="初始化本地 Node.js API 服务依赖（首次部署运行）")
    p_setup.add_argument("--proxy", type=str, default=None, help="可选 HTTP 代理地址，如 http://127.0.0.1:7897")
    p_setup.set_defaults(func=_cmd_setup)

    p_fetch = sub.add_parser("fetch-kugou", help="扫码登录酷狗并导出全部歌单至 output/kugou_export.json")
    p_fetch.add_argument("--include-collected", action="store_true", help="同时抓取收藏的他人歌单")
    p_fetch.add_argument("--relogin", action="store_true", help="忽略本地会话强制重新扫码")
    p_fetch.set_defaults(func=_cmd_fetch_kugou)

    p_dry = sub.add_parser("dry-run", help="只读预演：在目标平台搜索匹配并输出差异报告与 CSV")
    p_dry.add_argument("--target", choices=("netease", "qq"), required=True, help="目标音乐平台")
    p_dry.add_argument("--only", type=str, default=None, help="仅匹配指定名称的歌单")
    p_dry.add_argument("--no-live-fallback", action="store_true", help="关闭无录音室原版时的同歌手 Live 兜底")
    p_dry.add_argument("--cookie", type=str, default=None, help="QQ 音乐搜索防风控用 Cookie（可选）")
    p_dry.set_defaults(func=_cmd_dry_run)

    p_sms = sub.add_parser("send-sms", help="向手机号发送网易云登录短信验证码")
    p_sms.add_argument("--phone", required=True, help="网易云绑定手机号")
    p_sms.add_argument("--country-code", default="86", help="国家区号，默认 86")
    p_sms.set_defaults(func=_cmd_send_sms)

    p_apply = sub.add_parser("apply", help="将高置信度匹配歌曲安全写入目标平台歌单")
    p_apply.add_argument("--target", choices=("netease", "qq"), required=True, help="目标音乐平台")
    p_apply.add_argument("--only", type=str, default=None, help="仅写入指定名称的歌单")
    p_apply.add_argument("--no-live-fallback", action="store_true", help="关闭同歌手 Live 兜底")
    p_apply.add_argument("--relogin", action="store_true", help="忽略本地会话强制重新登录（网易云）")
    p_apply.add_argument("--phone", type=str, default=None, help="网易云手机号（配合 --captcha）")
    p_apply.add_argument("--captcha", type=str, default=None, help="网易云短信验证码")
    p_apply.add_argument("--cookie", type=str, default=None, help="浏览器 Cookie（网易云 MUSIC_U 或 QQ uin+qm_keyst）")
    p_apply.set_defaults(func=_cmd_apply)

    p_rev = sub.add_parser("apply-review", help="将 review_list.csv 中人工勾选（selected 列）的曲目批量补录进歌单")
    p_rev.add_argument("--target", choices=("netease", "qq"), required=True, help="目标音乐平台")
    p_rev.add_argument("--csv", type=str, default=None, help="自定义审核 CSV 路径（默认读取 output/<target>_review_list.csv）")
    p_rev.add_argument("--relogin", action="store_true", help="忽略本地会话强制重新登录（网易云）")
    p_rev.add_argument("--phone", type=str, default=None, help="网易云手机号（配合 --captcha）")
    p_rev.add_argument("--captcha", type=str, default=None, help="网易云短信验证码")
    p_rev.add_argument("--cookie", type=str, default=None, help="浏览器 Cookie")
    p_rev.set_defaults(func=_cmd_apply_review)

    p_clean = sub.add_parser("cleanup", help="一键删除本地临时登录会话与二维码图片")
    p_clean.set_defaults(func=_cmd_cleanup)

    return parser


def main(argv: Optional[list[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":
    raise SystemExit(main())
