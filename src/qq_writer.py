from __future__ import annotations

import asyncio
import json
import re
import sys
import time
from pathlib import Path
from typing import Any, Optional

from src.models import KugouPlaylist

if sys.platform == "win32":
    asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())


def parse_qq_cookie(cookie_str: str) -> dict[str, str]:
    """Parse browser Cookie header from y.qq.com into Credential fields."""
    kv: dict[str, str] = {}
    for part in cookie_str.split(";"):
        part = part.strip()
        if "=" not in part:
            continue
        k, v = part.split("=", 1)
        kv[k.strip()] = v.strip().strip('"')

    raw_uid = (
        kv.get("musicid")
        or kv.get("uin")
        or kv.get("p_uin")
        or kv.get("wxuin")
        or kv.get("o_cookie")
        or ""
    )
    cleaned_uid = re.sub(r"^[oO]+", "", raw_uid).lstrip("0") or "0"
    if not cleaned_uid.isdigit():
        digits = re.findall(r"\d+", raw_uid)
        cleaned_uid = digits[0].lstrip("0") if digits else ""

    musickey = (
        kv.get("qm_keyst")
        or kv.get("qqmusic_key")
        or kv.get("musickey")
        or ""
    )

    result: dict[str, str] = {
        "musicid": cleaned_uid,
        "musickey": musickey,
    }
    if kv.get("euin"):
        result["encrypt_uin"] = kv["euin"]
    if kv.get("wxopenid") or kv.get("psrf_qqopenid"):
        result["openid"] = kv.get("wxopenid") or kv.get("psrf_qqopenid", "")
    if kv.get("wxunionid") or kv.get("psrf_qqunionid"):
        result["unionid"] = kv.get("wxunionid") or kv.get("psrf_qqunionid", "")
    if kv.get("wxrefresh_token") or kv.get("psrf_qqrefresh_token"):
        result["refresh_token"] = kv.get("wxrefresh_token") or kv.get("psrf_qqrefresh_token", "")
    if kv.get("qqmusic_key", "").startswith("W_X") or kv.get("qm_keyst", "").startswith("W_X"):
        result["login_type"] = "1"  # WeChat
    else:
        result["login_type"] = "2"  # QQ
    return result


class _QQMusicApiAdapter:
    """Synchronous adapter around async qqmusic_api.Client."""

    def __init__(self) -> None:
        self._loop = asyncio.new_event_loop()
        self._client: Optional[Any] = None
        self.cred_data: dict[str, str] = {}

    def _build_credential(self) -> Any:
        from qqmusic_api import Credential

        musicid = int(self.cred_data.get("musicid") or 0)
        kwargs: dict[str, Any] = {
            "musicid": musicid,
            "musickey": self.cred_data.get("musickey", ""),
        }
        for opt_key in ("encrypt_uin", "openid", "unionid", "refresh_token"):
            if self.cred_data.get(opt_key):
                kwargs[opt_key] = self.cred_data[opt_key]
        if self.cred_data.get("login_type"):
            kwargs["login_type"] = int(self.cred_data["login_type"])
        return Credential(**kwargs)

    def _ensure_client(self) -> Any:
        from qqmusic_api import Client

        cred = self._build_credential()
        if self._client is None:
            self._client = Client(credential=cred)
        else:
            self._client.credential = cred
        return self._client

    def close(self) -> None:
        if self._client is not None:
            try:
                self._loop.run_until_complete(self._client.close())
            except Exception:
                pass
            self._client = None
        try:
            self._loop.close()
        except Exception:
            pass

    def get_created_playlists(self) -> list[dict[str, Any]]:
        client = self._ensure_client()
        uin = int(self.cred_data.get("musicid") or 0)
        res = self._loop.run_until_complete(client.user.get_created_songlist(uin))
        d = res.model_dump()
        # qqmusic-api-python v0.9+ uses `playlists` with `id`/`dirid`/`title`
        raw_lists = d.get("playlists") or d.get("v_playlist") or d.get("disslist") or []
        playlists: list[dict[str, Any]] = []
        for item in raw_lists:
            if not isinstance(item, dict):
                continue
            dirid = int(item.get("dirid") or item.get("dirId") or 0)
            tid = int(item.get("id") or item.get("tid") or item.get("diss_tid") or 0)
            name = str(
                item.get("title") or item.get("dirName") or item.get("diss_name") or ""
            ).strip()
            playlists.append({"dirid": dirid, "tid": tid, "diss_name": name})
        return playlists

    def create_playlist(self, name: str) -> int:
        client = self._ensure_client()
        last_err: Optional[Exception] = None
        for wait_sec in (0, 10, 25, 45):
            if wait_sec > 0:
                print(f"  QQ 音乐建单限流，等待 {wait_sec} 秒后重试创建「{name}」...", flush=True)
                time.sleep(wait_sec)
            try:
                res = self._loop.run_until_complete(client.songlist.create(name))
                d = res.model_dump()
                dirid = int(d.get("dirid") or d.get("dirId") or 0)
                if dirid:
                    time.sleep(3.0)
                    return dirid
                raise RuntimeError(f"Empty dirid returned when creating {name!r}: {d}")
            except Exception as exc:
                last_err = exc
                msg = str(exc).lower()
                if "rate" not in msg and "freq" not in msg and "频繁" not in msg and "405" not in msg:
                    break
        raise RuntimeError(f"Failed to create QQ Music playlist {name!r}: {last_err}")

    def get_playlist_song_ids(self, dirid: int, tid: int = 0) -> set[int]:
        client = self._ensure_client()
        song_ids: set[int] = set()
        if tid <= 0:
            for pl in self.get_created_playlists():
                if pl["dirid"] == dirid:
                    tid = pl.get("tid", 0)
                    break
        if tid <= 0:
            return song_ids

        page = 1
        page_size = 500
        while True:
            res = self._loop.run_until_complete(
                client.songlist.get_detail(tid, dirid=dirid, num=page_size, page=page, onlysong=True)
            )
            d = res.model_dump()
            # qqmusic-api-python v0.9+ returns tracks under `songs`
            songs = d.get("songs") or d.get("songlist") or []
            if not songs:
                break
            for s in songs:
                if isinstance(s, dict) and s.get("id"):
                    song_ids.add(int(s["id"]))
            if len(songs) < page_size:
                break
            page += 1
        return song_ids

    def add_songs(self, dirid: int, song_ids: list[int], tid: int = 0) -> bool:
        client = self._ensure_client()
        song_info = [(int(sid), 0) for sid in song_ids]
        last_err: Optional[Exception] = None
        for wait_sec in (0, 10, 25, 45):
            if wait_sec > 0:
                print(f"  QQ 音乐写入限流，等待 {wait_sec} 秒后重试...", flush=True)
                time.sleep(wait_sec)
            try:
                if dirid == 201:
                    ok = self._loop.run_until_complete(client.songlist.like_song(song_info))
                else:
                    ok = self._loop.run_until_complete(
                        client.songlist.add_songs(dirid, song_info, tid=tid)
                    )
                if ok:
                    return True
                last_err = RuntimeError("QQ Music add_songs returned False")
            except Exception as exc:
                last_err = exc
        raise RuntimeError(f"Failed to add songs to QQ playlist dirid={dirid}: {last_err}")


class QQMusicWriter:
    def __init__(
        self,
        session_path: Path,
        api: Optional[Any] = None,
    ) -> None:
        self.session_path = Path(session_path)
        self.api = api if api is not None else _QQMusicApiAdapter()
        self._playlist_tids: dict[int, int] = {}
        self._load_session()

    def _load_session(self) -> None:
        if not self.session_path.exists() or not hasattr(self.api, "cred_data"):
            return
        try:
            self.api.cred_data = json.loads(self.session_path.read_text(encoding="utf-8"))
        except Exception:
            pass

    def _save_session(self) -> None:
        if not hasattr(self.api, "cred_data"):
            return
        self.session_path.parent.mkdir(parents=True, exist_ok=True)
        self.session_path.write_text(
            json.dumps(self.api.cred_data, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )

    def has_valid_session(self) -> bool:
        cred = getattr(self.api, "cred_data", {})
        if not cred.get("musicid") or not cred.get("musickey"):
            return False
        try:
            self.api.get_created_playlists()
            return True
        except Exception:
            return False

    def login_with_cookie(self, cookie_str: str) -> dict[str, str]:
        parsed = parse_qq_cookie(cookie_str)
        if not parsed.get("musicid") or not parsed.get("musickey"):
            raise RuntimeError(
                "未能从 Cookie 中解析出有效的 uin/musicid 或 qm_keyst/qqmusic_key，请确认是从已登录的 y.qq.com 复制的完整 Cookie。"
            )
        if hasattr(self.api, "cred_data"):
            self.api.cred_data = parsed
        playlists = self.api.get_created_playlists()
        self._save_session()
        print(
            f"QQ 音乐 Cookie 登录成功！账号 ID: {parsed['musicid']}，检测到 {len(playlists)} 个自建歌单。"
        )
        return parsed

    def ensure_target_playlist(self, playlist: KugouPlaylist) -> int:
        existing = self.api.get_created_playlists()
        for p in existing:
            self._playlist_tids[int(p["dirid"])] = int(p.get("tid", 0))

        if playlist.is_liked:
            for p in existing:
                if int(p["dirid"]) == 201:
                    return 201
            return 201

        for p in existing:
            if str(p.get("diss_name", "")).strip() == playlist.name.strip():
                return int(p["dirid"])

        return int(self.api.create_playlist(playlist.name))

    def write_playlist_tracks(
        self,
        dirid: int,
        song_ids: list[int],
        batch_size: int = 30,
        delay_sec: float = 1.5,
    ) -> dict[str, int]:
        tid = self._playlist_tids.get(dirid, 0)
        existing = self.api.get_playlist_song_ids(dirid)
        to_add: list[int] = []
        seen: set[int] = set()
        skipped_existing = 0
        skipped_duplicate = 0

        for sid in song_ids:
            if sid in existing:
                skipped_existing += 1
                continue
            if sid in seen:
                skipped_duplicate += 1
                continue
            seen.add(sid)
            to_add.append(sid)

        chunks = [to_add[i : i + batch_size] for i in range(0, len(to_add), batch_size)]
        for idx, chunk in enumerate(reversed(chunks)):
            if tid:
                self.api.add_songs(dirid, chunk, tid=tid)
            else:
                self.api.add_songs(dirid, chunk)
            if delay_sec > 0 and idx < len(chunks) - 1:
                time.sleep(delay_sec)

        return {
            "added": len(to_add),
            "skipped_existing": skipped_existing,
            "skipped_duplicate": skipped_duplicate,
        }

    def close(self) -> None:
        if hasattr(self.api, "close"):
            self.api.close()
