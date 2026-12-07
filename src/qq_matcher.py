from __future__ import annotations

import asyncio
import sys
import time
from typing import Any, Callable, Optional

from src.models import NeteaseCandidate

if sys.platform == "win32":
    asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())


def parse_qq_song_item(item: dict[str, Any]) -> NeteaseCandidate:
    """Convert a QQ Music song dict (or Pydantic model_dump) into NeteaseCandidate."""
    song_id = int(item.get("id") or 0)
    song_mid = str(item.get("mid") or "").strip()
    song_type = int(item.get("type") or 0)
    name = str(item.get("name") or item.get("title") or "").strip()

    singers_raw = item.get("singer") or []
    artists = [
        str(s.get("name") or "").strip()
        for s in singers_raw
        if isinstance(s, dict) and str(s.get("name") or "").strip()
    ]

    album_raw = item.get("album") or {}
    album = str(album_raw.get("name") or "").strip() if isinstance(album_raw, dict) else ""

    interval_sec = int(item.get("interval") or 0)
    duration_ms = interval_sec * 1000

    pay_raw = item.get("pay") or {}
    fee = int(pay_raw.get("pay_play", 0)) if isinstance(pay_raw, dict) else 0

    # Determine playability:
    # - If raw `action.switch` is present, bit 0 (switch & 1) == 0 means unplayable/grey.
    # - Otherwise check `status` (in QQ Music search models, status == 0 is normal;
    #   status == 31 or negative indicates unavailable/removed).
    st = 0
    action_raw = item.get("action")
    if isinstance(action_raw, dict) and "switch" in action_raw:
        sw = int(action_raw.get("switch") or 0)
        if sw == 0 or (sw & 1) == 0:
            st = -200
    else:
        status_val = item.get("status")
        if status_val is not None:
            try:
                if int(status_val) not in (0, 1):
                    st = -200
            except (TypeError, ValueError):
                pass

    return NeteaseCandidate(
        song_id=song_id,
        name=name,
        artists=artists,
        album=album,
        duration_ms=duration_ms,
        fee=fee,
        st=st,
        score=0.0,
        reason="",
        song_mid=song_mid,
        song_type=song_type,
    )


class QQSearchSession:
    """Persistent async-backed QQ Music search session using a single event loop."""

    def __init__(
        self,
        delay_sec: float = 0.35,
        cred_data: Optional[dict[str, str]] = None,
    ) -> None:
        self.delay_sec = delay_sec
        self.cred_data = cred_data or {}
        self._loop = asyncio.new_event_loop()
        self._client: Optional[Any] = None

    def _ensure_client(self) -> Any:
        if self._client is None:
            from qqmusic_api import Client, Credential

            if self.cred_data.get("musicid") and self.cred_data.get("musickey"):
                kwargs: dict[str, Any] = {
                    "musicid": int(self.cred_data["musicid"]),
                    "musickey": self.cred_data["musickey"],
                }
                for opt_key in ("encrypt_uin", "openid", "unionid", "refresh_token"):
                    if self.cred_data.get(opt_key):
                        kwargs[opt_key] = self.cred_data[opt_key]
                if self.cred_data.get("login_type"):
                    kwargs["login_type"] = int(self.cred_data["login_type"])
                self._client = Client(credential=Credential(**kwargs))
            else:
                self._client = Client()
        return self._client

    def search(self, keywords: str, limit: int = 8) -> list[NeteaseCandidate]:
        client = self._ensure_client()
        last_err: Optional[Exception] = None
        for attempt, wait_sec in enumerate((0, 3, 10)):
            if wait_sec > 0:
                time.sleep(wait_sec)
            try:
                if self.delay_sec > 0:
                    time.sleep(self.delay_sec)
                res = self._loop.run_until_complete(
                    client.search.search_by_type(keywords, num=limit, highlight=False)
                )
                songs = res.song or []
                return [parse_qq_song_item(s.model_dump()) for s in songs]
            except Exception as exc:
                last_err = exc
        raise RuntimeError(f"QQ Music search failed for {keywords!r}: {last_err}")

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

    def __enter__(self) -> Callable[[str, int], list[NeteaseCandidate]]:
        return self.search

    def __exit__(self, exc_type, exc, tb) -> None:
        self.close()


def build_qq_search_fn(delay_sec: float = 0.2) -> Callable[[str, int], list[NeteaseCandidate]]:
    session = QQSearchSession(delay_sec=delay_sec)
    return session.search
