from __future__ import annotations

import base64
import json
import time
from pathlib import Path
from typing import Any, Optional

import qrcode
import requests

from src.models import KugouPlaylist, KugouTrack, parse_kugou_track_name


class KugouClient:
    """Client for local MakcRe/KuGouMusicApi server."""

    def __init__(
        self,
        base_url: str,
        session_path: Path,
        http_session: Optional[requests.Session] = None,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.session_path = Path(session_path)
        if http_session is not None:
            self.http = http_session
        else:
            self.http = requests.Session()
            # Never route localhost API calls through system proxy
            self.http.trust_env = False
        self.userid: int = 0
        self.token: str = ""
        self.dfid: str = ""
        self._load_session()

    def _load_session(self) -> None:
        if not self.session_path.exists():
            return
        try:
            data = json.loads(self.session_path.read_text(encoding="utf-8"))
            self.userid = int(data.get("userid", 0))
            self.token = str(data.get("token", ""))
            self.dfid = str(data.get("dfid", ""))
            for k, v in data.get("cookies", {}).items():
                self.http.cookies.set(k, str(v))
        except Exception:
            pass

    def _save_session(self) -> None:
        self.session_path.parent.mkdir(parents=True, exist_ok=True)
        cookies_dict = {}
        try:
            cookies_dict = dict(self.http.cookies.items())
        except Exception:
            pass
        if self.userid:
            cookies_dict["userid"] = str(self.userid)
        if self.token:
            cookies_dict["token"] = self.token
        if self.dfid:
            cookies_dict["dfid"] = self.dfid
        payload = {
            "userid": self.userid,
            "token": self.token,
            "dfid": self.dfid,
            "cookies": cookies_dict,
        }
        self.session_path.write_text(
            json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8"
        )

    def _get(self, path: str, params: Optional[dict[str, Any]] = None, retries: int = 3) -> dict:
        url = f"{self.base_url}{path}"
        last_err: Optional[Exception] = None
        for attempt in range(retries):
            try:
                resp = self.http.get(url, params=params, timeout=20)
                return resp.json()
            except Exception as exc:
                last_err = exc
                if attempt < retries - 1:
                    time.sleep(1.0 * (attempt + 1))
        raise RuntimeError(f"GET {url} failed after {retries} retries: {last_err}")

    def register_device(self) -> str:
        data = self._get("/register/dev")
        dfid = (data.get("data") or {}).get("dfid", "")
        if dfid:
            self.dfid = str(dfid)
            self.http.cookies.set("dfid", self.dfid)
            self._save_session()
        return self.dfid

    def has_valid_session(self) -> bool:
        return bool(self.userid and self.token)

    def login_qr(
        self,
        qr_png_path: Path,
        poll_interval: float = 2.0,
        timeout: float = 180.0,
    ) -> dict:
        if not self.dfid:
            self.register_device()

        key_resp = self._get("/login/qr/key")
        key_data = key_resp.get("data") or {}
        qrcode_key = key_data.get("qrcode") or key_data.get("key") or ""
        if not qrcode_key:
            raise RuntimeError(f"Failed to obtain Kugou QR key: {key_resp}")

        create_resp = self._get(
            "/login/qr/create", params={"key": qrcode_key, "qrimg": "true"}
        )
        create_data = create_resp.get("data") or {}
        qr_url = create_data.get("url", "")
        base64_img = create_data.get("base64", "")

        qr_png_path.parent.mkdir(parents=True, exist_ok=True)
        if base64_img and "," in base64_img:
            raw_b64 = base64_img.split(",", 1)[1]
            qr_png_path.write_bytes(base64.b64decode(raw_b64))
        elif qr_url:
            img = qrcode.make(qr_url)
            img.save(str(qr_png_path))

        if qr_url:
            qr = qrcode.QRCode(border=1)
            qr.add_data(qr_url)
            qr.make(fit=True)
            qr.print_ascii(invert=True)

        if qr_png_path.exists() and not __import__("os").environ.get("PYTEST_CURRENT_TEST"):
            try:
                __import__("os").startfile(str(qr_png_path))
            except Exception:
                pass

        print(f"\n请使用手机【酷狗音乐 App】扫描二维码登录（二维码图片已保存至: {qr_png_path}）", flush=True)

        deadline = time.time() + timeout
        last_status = None
        while time.time() < deadline:
            check_resp = self._get(
                "/login/qr/check",
                params={"key": qrcode_key, "timestamp": int(time.time() * 1000)},
            )
            cdata = check_resp.get("data") or {}
            status = cdata.get("status")
            if status != last_status:
                if status == 1:
                    print("等待酷狗 App 扫码...")
                elif status == 2:
                    print("已扫码，请在手机上点击【确认登录】...")
                elif status == 0:
                    raise TimeoutError("酷狗登录二维码已过期，请重新运行命令。")
                last_status = status

            if status == 4:
                self.userid = int(cdata.get("userid", 0))
                self.token = str(cdata.get("token", ""))
                self.http.cookies.set("userid", str(self.userid))
                self.http.cookies.set("token", self.token)
                self._save_session()
                print(f"酷狗登录成功！用户 ID: {self.userid}，昵称: {cdata.get('nickname', '')}")
                return cdata

            time.sleep(poll_interval)

        raise TimeoutError("等待酷狗扫码登录超时。")

    def fetch_playlist_tracks(
        self, global_collection_id: str, page_size: int = 100
    ) -> list[KugouTrack]:
        tracks: list[KugouTrack] = []
        page = 1
        total_count: Optional[int] = None

        while True:
            resp = self._get(
                "/playlist/track/all",
                params={
                    "id": global_collection_id,
                    "page": page,
                    "pagesize": page_size,
                },
            )
            data = resp.get("data") or {}
            if total_count is None and "count" in data:
                try:
                    total_count = int(data["count"])
                except (TypeError, ValueError):
                    total_count = None

            songs = data.get("songs") or data.get("info") or []
            if not songs:
                break

            for s in songs:
                raw_name = str(s.get("name") or s.get("filename") or "").strip()
                artists, song_name = parse_kugou_track_name(raw_name)
                if not artists and isinstance(s.get("singerinfo"), list):
                    artists = [
                        str(si.get("name", "")).strip()
                        for si in s["singerinfo"]
                        if si.get("name")
                    ]
                album_info = s.get("albuminfo")
                album = ""
                if isinstance(album_info, dict):
                    album = str(album_info.get("name") or "").strip()
                elif isinstance(s.get("remark"), str):
                    album = s["remark"].strip()

                duration_ms = int(s.get("timelen") or s.get("timelength") or 0)
                tracks.append(
                    KugouTrack(
                        hash=str(s.get("hash") or ""),
                        raw_name=raw_name,
                        song_name=song_name,
                        artists=artists,
                        album=album,
                        duration_ms=duration_ms,
                    )
                )

            if len(songs) < page_size:
                break
            if total_count is not None and len(tracks) >= total_count:
                break
            page += 1
            time.sleep(0.2)

        return tracks

    def fetch_all_playlists(self, include_collected: bool = False) -> list[KugouPlaylist]:
        resp = self._get(
            "/user/playlist",
            params={"page": 1, "pagesize": 200},
        )
        data = resp.get("data") or {}
        owner_uid = int(data.get("userid") or self.userid or 0)
        raw_lists = data.get("info") or []

        playlists: list[KugouPlaylist] = []
        for item in raw_lists:
            list_id = str(item.get("listid") or "")
            gcid = str(item.get("global_collection_id") or "")
            name = str(item.get("name") or "").strip()
            if not gcid or not name:
                continue
            # Skip internal/empty system placeholders like "默认收藏" if count == 0 and listid == 1
            creator_uid = int(item.get("list_create_userid") or 0)
            is_liked = list_id == "2" or name == "我喜欢"
            is_self_created = is_liked or (owner_uid != 0 and creator_uid == owner_uid) or creator_uid == 0
            include = is_self_created or include_collected
            reported_count = int(item.get("count") or 0)

            tracks: list[KugouTrack] = []
            if include and reported_count > 0:
                tracks = self.fetch_playlist_tracks(gcid)

            playlists.append(
                KugouPlaylist(
                    list_id=list_id,
                    global_collection_id=gcid,
                    name=name,
                    is_liked=is_liked,
                    is_self_created=is_self_created,
                    include=include,
                    reported_count=reported_count,
                    tracks=tracks,
                )
            )

        return playlists
