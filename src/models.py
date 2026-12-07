from __future__ import annotations

import json
import re
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Literal


_ARTIST_SPLIT_RE = re.compile(r"[、/&,，]+")


@dataclass
class KugouTrack:
    hash: str
    raw_name: str
    song_name: str
    artists: list[str]
    album: str = ""
    duration_ms: int = 0


@dataclass
class KugouPlaylist:
    list_id: str
    global_collection_id: str
    name: str
    is_liked: bool
    is_self_created: bool
    include: bool
    reported_count: int
    tracks: list[KugouTrack] = field(default_factory=list)


@dataclass
class NeteaseCandidate:
    song_id: int
    name: str
    artists: list[str]
    album: str
    duration_ms: int
    fee: int
    st: int
    score: float
    reason: str
    song_mid: str = ""
    song_type: int = 0


@dataclass
class MatchResult:
    kugou_track: KugouTrack
    status: Literal["auto_match", "needs_review", "not_found"]
    best: NeteaseCandidate | None
    candidates: list[NeteaseCandidate] = field(default_factory=list)


def parse_kugou_track_name(raw_name: str) -> tuple[list[str], str]:
    """Parse Kugou 'Artist A、Artist B - Song Name' format into (artists, song_name).

    Splits only on the first ' - ' so hyphens inside song titles (e.g. 'Song - Remix')
    are preserved.
    """
    cleaned = raw_name.strip()
    if " - " not in cleaned:
        return [], cleaned
    artist_part, song_part = cleaned.split(" - ", 1)
    artists = [a.strip() for a in _ARTIST_SPLIT_RE.split(artist_part) if a.strip()]
    return artists, song_part.strip()


def save_export(playlists: list[KugouPlaylist], path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = [asdict(pl) for pl in playlists]
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")


def load_export(path: Path) -> list[KugouPlaylist]:
    raw = json.loads(path.read_text(encoding="utf-8"))
    playlists: list[KugouPlaylist] = []
    for item in raw:
        tracks = [KugouTrack(**t) for t in item.get("tracks", [])]
        playlists.append(
            KugouPlaylist(
                list_id=str(item["list_id"]),
                global_collection_id=str(item["global_collection_id"]),
                name=str(item["name"]),
                is_liked=bool(item["is_liked"]),
                is_self_created=bool(item["is_self_created"]),
                include=bool(item["include"]),
                reported_count=int(item["reported_count"]),
                tracks=tracks,
            )
        )
    return playlists
