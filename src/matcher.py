from __future__ import annotations

import json
import re
import time
import unicodedata
from dataclasses import asdict
from difflib import SequenceMatcher
from pathlib import Path
from typing import Callable, Optional

import requests
from opencc import OpenCC

from src.models import KugouTrack, KugouPlaylist, MatchResult, NeteaseCandidate

_CC = OpenCC("t2s")
_PUNCT_RE = re.compile(r"[^\w\u4e00-\u9fff]+", re.UNICODE)
_BRACKET_RE = re.compile(r"[\(\[（【]([^\)\]）】]+)[\)\]）】]")

_TAG_PATTERNS: list[tuple[str, re.Pattern]] = [
    ("instrumental", re.compile(r"(伴奏|instrumental|karaoke|off\s*vocal|纯音乐版)", re.I)),
    ("cover", re.compile(r"(翻唱|cover|女生版|男生版|烟嗓版|吉他弹唱)", re.I)),
    ("dj", re.compile(r"(\bdj\b|dj版|慢摇|电音版|串烧)", re.I)),
    ("remix", re.compile(r"(remix|混音|mashup|edit)", re.I)),
    ("live", re.compile(r"(\blive\b|现场|演唱会|音乐会|unplugged)", re.I)),
]


def normalize_text(text: str) -> str:
    if not text:
        return ""
    s = unicodedata.normalize("NFKC", text)
    s = _CC.convert(s)
    s = s.lower()
    s = _PUNCT_RE.sub(" ", s)
    return " ".join(s.split())


def extract_version_tags(title: str) -> tuple[str, set[str]]:
    tags: set[str] = set()
    s = unicodedata.normalize("NFKC", title or "")
    s = _CC.convert(s)

    def _inspect(segment: str) -> None:
        for tag, pat in _TAG_PATTERNS:
            if pat.search(segment):
                tags.add(tag)

    for m in _BRACKET_RE.finditer(s):
        _inspect(m.group(1))
    _inspect(s)

    # Strip parenthetical annotations (e.g. "(Live)", "(feat. XXX)", "(电影主题曲)")
    base = _BRACKET_RE.sub(" ", s)
    # Strip trailing " - Live" / " - Remix" / " - DJ版"
    base = re.sub(
        r"\s*-\s*(live|remix|dj.*|伴奏|instrumental|cover|翻唱)\s*$",
        "",
        base,
        flags=re.I,
    )
    return normalize_text(base), tags


def score_candidate(kugou: KugouTrack, cand: NeteaseCandidate) -> tuple[float, str]:
    kg_base, kg_tags = extract_version_tags(kugou.song_name)
    nc_base, nc_tags = extract_version_tags(cand.name)

    reasons: list[str] = []

    # 1. Title similarity (0 - 45)
    if kg_base and kg_base == nc_base:
        title_score = 45.0
    else:
        ratio = SequenceMatcher(None, kg_base, nc_base).ratio() if (kg_base and nc_base) else 0.0
        if kg_base and nc_base and (kg_base in nc_base or nc_base in kg_base):
            ratio = max(ratio, 0.85)
        title_score = 45.0 * ratio
        if ratio < 0.85:
            reasons.append(f"title_sim={ratio:.2f}")

    # 2. Artist similarity (0 - 35)
    kg_artists = {normalize_text(a) for a in kugou.artists if normalize_text(a)}
    nc_artists = {normalize_text(a) for a in cand.artists if normalize_text(a)}

    if not kg_artists:
        artist_score = 20.0
    elif kg_artists & nc_artists:
        overlap = len(kg_artists & nc_artists) / len(kg_artists)
        artist_score = 35.0 if overlap >= 0.5 else 28.0
    else:
        best_a = 0.0
        for ka in kg_artists:
            for na in nc_artists:
                if ka in na or na in ka:
                    best_a = max(best_a, 0.9)
                else:
                    best_a = max(best_a, SequenceMatcher(None, ka, na).ratio())
        artist_score = 35.0 * best_a
        if best_a < 0.7:
            reasons.append("artist_mismatch")

    # 3. Duration proximity (0 - 20)
    if kugou.duration_ms > 0 and cand.duration_ms > 0:
        diff_sec = abs(kugou.duration_ms - cand.duration_ms) / 1000.0
        if diff_sec <= 5.0:
            dur_score = 20.0
        elif diff_sec <= 15.0:
            dur_score = 12.0
        elif diff_sec <= 30.0:
            dur_score = 5.0
            reasons.append(f"dur_diff={int(diff_sec)}s")
        else:
            dur_score = 0.0
            reasons.append(f"dur_diff={int(diff_sec)}s")
    else:
        dur_score = 10.0

    score = title_score + artist_score + dur_score

    # 4. Version consistency penalty/bonus
    extra_tags = nc_tags - kg_tags
    if extra_tags & {"instrumental", "cover", "dj"}:
        score -= 45.0
        reasons.append(f"unwanted_ver={','.join(sorted(extra_tags))}")
    elif extra_tags & {"live", "remix"}:
        score -= 25.0
        reasons.append(f"unwanted_ver={','.join(sorted(extra_tags))}")
    elif kg_tags and (kg_tags & nc_tags):
        score = min(100.0, score + 5.0)

    if cand.st < 0:
        reasons.append("no_copyright")

    score = max(0.0, min(100.0, round(score, 1)))
    reason_str = "; ".join(reasons) if reasons else "exact"
    return score, reason_str


def build_netease_http_search(
    base_url: str = "http://127.0.0.1:3001",
    delay_sec: float = 0.2,
) -> Callable[[str, int], list[NeteaseCandidate]]:
    sess = requests.Session()
    sess.trust_env = False
    url = f"{base_url.rstrip('/')}/cloudsearch"

    def _search(keywords: str, limit: int = 8) -> list[NeteaseCandidate]:
        last_err: Optional[Exception] = None
        for attempt in range(3):
            try:
                if delay_sec > 0:
                    time.sleep(delay_sec)
                resp = sess.get(
                    url,
                    params={"keywords": keywords, "type": 1, "limit": limit},
                    timeout=15,
                )
                data = resp.json()
                songs = (data.get("result") or {}).get("songs") or []
                candidates: list[NeteaseCandidate] = []
                for s in songs:
                    priv = s.get("privilege") or {}
                    st = int(priv.get("st", 0))
                    fee = int(s.get("fee", priv.get("fee", 0)))
                    artists = [str(a.get("name", "")).strip() for a in (s.get("ar") or []) if a.get("name")]
                    album = str((s.get("al") or {}).get("name") or "").strip()
                    candidates.append(
                        NeteaseCandidate(
                            song_id=int(s["id"]),
                            name=str(s.get("name") or "").strip(),
                            artists=artists,
                            album=album,
                            duration_ms=int(s.get("dt") or 0),
                            fee=fee,
                            st=st,
                            score=0.0,
                            reason="",
                        )
                    )
                return candidates
            except Exception as exc:
                last_err = exc
                if attempt < 2:
                    time.sleep(1.0 * (attempt + 1))
        raise RuntimeError(f"NetEase search failed for {keywords!r}: {last_err}")

    return _search


class NeteaseMatcher:
    AUTO_MATCH_THRESHOLD = 80.0

    def __init__(
        self,
        cache_path: Path,
        search_fn: Optional[Callable[[str, int], list[NeteaseCandidate]]] = None,
        netease_base_url: str = "http://127.0.0.1:3001",
        allow_live_fallback: bool = False,
    ) -> None:
        self.cache_path = Path(cache_path)
        self.search_fn = search_fn or build_netease_http_search(netease_base_url)
        self.allow_live_fallback = allow_live_fallback
        self._cache: dict[str, dict] = {}
        self._load_cache()

    def _cache_key(self, track: KugouTrack) -> str:
        return f"{track.hash}|{track.raw_name}"

    def _load_cache(self) -> None:
        if not self.cache_path.exists():
            return
        try:
            self._cache = json.loads(self.cache_path.read_text(encoding="utf-8"))
        except Exception:
            self._cache = {}

    def save_cache(self) -> None:
        self.cache_path.parent.mkdir(parents=True, exist_ok=True)
        self.cache_path.write_text(
            json.dumps(self._cache, ensure_ascii=False, indent=2), encoding="utf-8"
        )

    def _deserialize_result(self, track: KugouTrack, entry: dict) -> MatchResult:
        best = NeteaseCandidate(**entry["best"]) if entry.get("best") else None
        cands = [NeteaseCandidate(**c) for c in entry.get("candidates", [])]
        return MatchResult(
            kugou_track=track,
            status=entry["status"],
            best=best,
            candidates=cands,
        )

    def _is_live_fallback_eligible(self, cand: NeteaseCandidate) -> bool:
        if not self.allow_live_fallback or cand.st < 0:
            return False
        if "unwanted_ver=live" not in cand.reason:
            return False
        if "artist_mismatch" in cand.reason or "title_sim=" in cand.reason:
            return False
        # Without the -25 live penalty, score >= 80 means exact title + artist match
        return (cand.score + 25.0) >= self.AUTO_MATCH_THRESHOLD

    def _classify_scored(
        self, track: KugouTrack, scored: list[NeteaseCandidate]
    ) -> MatchResult:
        if not scored:
            return MatchResult(kugou_track=track, status="not_found", best=None, candidates=[])
        top = scored[0]
        if top.score >= self.AUTO_MATCH_THRESHOLD and top.st >= 0:
            return MatchResult(
                kugou_track=track,
                status="auto_match",
                best=top,
                candidates=scored[:3],
            )
        if self.allow_live_fallback:
            for c in scored:
                if self._is_live_fallback_eligible(c):
                    return MatchResult(
                        kugou_track=track,
                        status="auto_match",
                        best=c,
                        candidates=scored[:3],
                    )
        return MatchResult(
            kugou_track=track,
            status="needs_review",
            best=None,
            candidates=scored[:3],
        )

    def match_track(self, track: KugouTrack) -> MatchResult:
        key = self._cache_key(track)
        if key in self._cache:
            cached = self._deserialize_result(track, self._cache[key])
            if cached.status != "auto_match" and self.allow_live_fallback and cached.candidates:
                return self._classify_scored(track, cached.candidates)
            return cached

        query_parts = [track.song_name]
        if track.artists:
            query_parts.append(" ".join(track.artists[:2]))
        query = " ".join(p for p in query_parts if p).strip() or track.raw_name

        raw_cands = self.search_fn(query, 8)
        scored: list[NeteaseCandidate] = []
        for c in raw_cands:
            sc, reason = score_candidate(track, c)
            scored.append(
                NeteaseCandidate(
                    song_id=c.song_id,
                    name=c.name,
                    artists=list(c.artists),
                    album=c.album,
                    duration_ms=c.duration_ms,
                    fee=c.fee,
                    st=c.st,
                    score=sc,
                    reason=reason,
                    song_mid=c.song_mid,
                    song_type=c.song_type,
                )
            )

        # Prefer playable (st >= 0) first when scores are comparable, then highest score
        scored.sort(key=lambda c: (c.st >= 0, c.score), reverse=True)
        result = self._classify_scored(track, scored)

        self._cache[key] = {
            "status": result.status,
            "best": asdict(result.best) if result.best else None,
            "candidates": [asdict(c) for c in result.candidates],
        }
        return result
