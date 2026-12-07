from __future__ import annotations

import base64
import json
import time
from pathlib import Path
from typing import Any, Optional

import qrcode
import requests

from src.models import KugouPlaylist


class _NeteaseHttpAdapter:
    """Thin HTTP adapter over local @neteasecloudmusicapienhanced/api."""

    def __init__(self, base_url: str = "http://127.0.0.1:3001") -> None:
        self.base_url = base_url.rstrip("/")
        self.http = requests.Session()
        self.http.trust_env = False
        self.cookie: str = ""
        self.uid: int = 0

    def _post(self, path: str, data: Optional[dict[str, Any]] = None) -> dict:
        payload = dict(data or {})
        if self.cookie:
            payload["cookie"] = self.cookie
        resp = self.http.post(
            f"{self.base_url}{path}",
            params={"timestamp": int(time.time() * 1000)},
            data=payload,
            timeout=20,
        )
        return resp.json()

    def _get(self, path: str, params: Optional[dict[str, Any]] = None) -> dict:
        q = dict(params or {})
        q["timestamp"] = int(time.time() * 1000)
        if self.cookie:
            q["cookie"] = self.cookie
        resp = self.http.get(f"{self.base_url}{path}", params=q, timeout=20)
        return resp.json()

    def get_qr_key(self) -> str:
        resp = self._get("/login/qr/key")
        key = (resp.get("data") or {}).get("unikey", "")
        if not key:
            raise RuntimeError(f"Failed to get NetEase QR key: {resp}")
        return str(key)

    def create_qr(self, key: str) -> tuple[str, str]:
        resp = self._get("/login/qr/create", {"key": key, "qrimg": "true"})
        data = resp.get("data") or {}
        return str(data.get("qrurl", "")), str(data.get("qrimg", ""))

    def check_qr(self, key: str) -> dict:
        return self._get("/login/qr/check", {"key": key})

    def send_sms_captcha(self, phone: str, country_code: str = "86") -> dict:
        resp = self._get("/captcha/sent", {"phone": phone, "ctcode": country_code})
        if resp.get("code") != 200:
            raise RuntimeError(f"发送短信验证码失败: {resp}")
        return resp

    def login_sms(self, phone: str, captcha: str, country_code: str = "86") -> dict:
        resp = self._post(
            "/login/cellphone",
            {"phone": phone, "captcha": captcha, "countrycode": country_code},
        )
        if resp.get("code") != 200:
            raise RuntimeError(f"短信验证码登录失败: {resp}")
        return resp

    def get_login_status(self) -> dict:
        resp = self._post("/login/status")
        data = resp.get("data") or {}
        account = data.get("account") or {}
        profile = data.get("profile") or {}
        if account.get("id"):
            self.uid = int(account["id"])
        return {"uid": self.uid, "nickname": profile.get("nickname", "")}

    def get_user_playlists(self) -> list[dict]:
        if not self.uid:
            self.get_login_status()
        resp = self._post("/user/playlist", {"uid": self.uid, "limit": 200})
        return list(resp.get("playlist") or [])

    def get_playlist_track_ids(self, playlist_id: int) -> set[int]:
        ids: set[int] = set()
        offset = 0
        limit = 500
        while True:
            resp = self._post(
                "/playlist/track/all",
                {"id": playlist_id, "limit": limit, "offset": offset},
            )
            songs = resp.get("songs") or []
            if not songs:
                break
            for s in songs:
                ids.add(int(s["id"]))
            if len(songs) < limit:
                break
            offset += limit
        return ids

    def create_playlist(self, name: str) -> int:
        last_resp: dict = {}
        for attempt, wait_sec in enumerate((0, 15, 30, 60)):
            if wait_sec > 0:
                print(f"  网易云创建歌单限流 (405)，等待 {wait_sec} 秒后重试创建「{name}」...", flush=True)
                time.sleep(wait_sec)
            resp = self._post("/playlist/create", {"name": name})
            last_resp = resp
            pid = resp.get("id") or (resp.get("playlist") or {}).get("id")
            if pid:
                time.sleep(5.0)
                return int(pid)
            if resp.get("code") != 405:
                break
        raise RuntimeError(f"Failed to create NetEase playlist {name!r}: {last_resp}")

    def add_tracks(self, playlist_id: int, track_ids: list[int]) -> dict:
        tracks_str = ",".join(str(t) for t in track_ids)
        last_resp: dict = {}
        for wait_sec in (0, 10, 25, 45):
            if wait_sec > 0:
                print(f"  网易云写入歌曲限流 (405)，等待 {wait_sec} 秒后重试...", flush=True)
                time.sleep(wait_sec)
            resp = self._post(
                "/playlist/tracks",
                {"op": "add", "pid": playlist_id, "tracks": tracks_str},
            )
            last_resp = resp
            code = resp.get("status") or (resp.get("body") or {}).get("code") or resp.get("code")
            if code in (200, 502):
                return resp
            if resp.get("code") != 405 and (resp.get("body") or {}).get("code") != 405:
                break
        raise RuntimeError(f"Failed to add tracks to playlist {playlist_id}: {last_resp}")


class NeteaseWriter:
    def __init__(
        self,
        session_path: Path,
        api: Optional[Any] = None,
        base_url: str = "http://127.0.0.1:3001",
    ) -> None:
        self.session_path = Path(session_path)
        self.api = api if api is not None else _NeteaseHttpAdapter(base_url=base_url)
        self._load_session()

    def _load_session(self) -> None:
        if not self.session_path.exists() or not hasattr(self.api, "cookie"):
            return
        try:
            data = json.loads(self.session_path.read_text(encoding="utf-8"))
            self.api.cookie = str(data.get("cookie", ""))
            self.api.uid = int(data.get("uid", 0))
        except Exception:
            pass

    def _save_session(self, nickname: str = "") -> None:
        if not hasattr(self.api, "cookie"):
            return
        self.session_path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "uid": getattr(self.api, "uid", 0),
            "nickname": nickname,
            "cookie": getattr(self.api, "cookie", ""),
        }
        self.session_path.write_text(
            json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8"
        )

    def has_valid_session(self) -> bool:
        if not getattr(self.api, "cookie", ""):
            return False
        try:
            info = self.api.get_login_status()
            return bool(info.get("uid"))
        except Exception:
            return False

    def login_qr(
        self,
        qr_png_path: Path,
        poll_interval: float = 2.0,
        timeout: float = 180.0,
    ) -> dict:
        key = self.api.get_qr_key()
        qr_url, qr_img = self.api.create_qr(key)

        qr_png_path.parent.mkdir(parents=True, exist_ok=True)
        if qr_img and "," in qr_img:
            qr_png_path.write_bytes(base64.b64decode(qr_img.split(",", 1)[1]))
        elif qr_url:
            qrcode.make(qr_url).save(str(qr_png_path))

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

        print(f"\n请使用手机【网易云音乐 App】扫描二维码登录（二维码图片已保存至: {qr_png_path}）", flush=True)

        deadline = time.time() + timeout
        last_code = None
        while time.time() < deadline:
            res = self.api.check_qr(key)
            code = res.get("code")
            if code != last_code:
                if code == 801:
                    print("等待网易云 App 扫码...")
                elif code == 802:
                    print("已扫码，请在手机上点击【确认登录】...")
                elif code == 800:
                    raise TimeoutError("网易云登录二维码已过期，请重新运行命令。")
                last_code = code

            if code == 803:
                self.api.cookie = str(res.get("cookie", ""))
                info = self.api.get_login_status()
                self._save_session(nickname=str(info.get("nickname", "")))
                print(
                    f"网易云登录成功！用户 ID: {info.get('uid')}，昵称: {info.get('nickname', '')}"
                )
                return info

            time.sleep(poll_interval)

        raise TimeoutError("等待网易云扫码登录超时。")

    def send_sms_captcha(self, phone: str, country_code: str = "86") -> dict:
        return self.api.send_sms_captcha(phone, country_code)

    def login_sms(self, phone: str, captcha: str, country_code: str = "86") -> dict:
        res = self.api.login_sms(phone, captcha, country_code)
        self.api.cookie = str(res.get("cookie", ""))
        info = self.api.get_login_status()
        self._save_session(nickname=str(info.get("nickname", "")))
        print(f"网易云短信登录成功！用户 ID: {info.get('uid')}，昵称: {info.get('nickname', '')}")
        return info

    def login_with_cookie(self, cookie_str: str) -> dict:
        cleaned = cookie_str.strip()
        if "=" not in cleaned:
            cleaned = f"MUSIC_U={cleaned}"
        self.api.cookie = cleaned
        info = self.api.get_login_status()
        if not info.get("uid"):
            raise RuntimeError("提供的 Cookie 无效或已过期，未能识别网易云账号。")
        self._save_session(nickname=str(info.get("nickname", "")))
        print(f"网易云 Cookie 登录成功！用户 ID: {info.get('uid')}，昵称: {info.get('nickname', '')}")
        return info

    def ensure_target_playlist(self, playlist: KugouPlaylist) -> int:
        user_playlists = self.api.get_user_playlists()
        if playlist.is_liked:
            for p in user_playlists:
                if int(p.get("specialType", 0)) == 5:
                    return int(p["id"])
            raise RuntimeError("未能找到网易云账号的「我喜欢的音乐」歌单。")

        for p in user_playlists:
            if str(p.get("name", "")).strip() == playlist.name.strip():
                return int(p["id"])

        return int(self.api.create_playlist(playlist.name))

    def write_playlist_tracks(
        self,
        playlist_id: int,
        track_ids: list[int],
        batch_size: int = 50,
        delay_sec: float = 1.0,
    ) -> dict[str, int]:
        existing = self.api.get_playlist_track_ids(playlist_id)
        to_add: list[int] = []
        seen: set[int] = set()
        skipped_existing = 0
        skipped_duplicate = 0

        for tid in track_ids:
            if tid in existing:
                skipped_existing += 1
                continue
            if tid in seen:
                skipped_duplicate += 1
                continue
            seen.add(tid)
            to_add.append(tid)

        # NetEase prepends newly added tracks to the top of a playlist,
        # so adding chunks from tail to head preserves Kugou's top-to-bottom order.
        chunks = [to_add[i : i + batch_size] for i in range(0, len(to_add), batch_size)]
        for idx, chunk in enumerate(reversed(chunks)):
            self.api.add_tracks(playlist_id, chunk)
            if delay_sec > 0 and idx < len(chunks) - 1:
                time.sleep(delay_sec)

        return {
            "added": len(to_add),
            "skipped_existing": skipped_existing,
            "skipped_duplicate": skipped_duplicate,
        }
