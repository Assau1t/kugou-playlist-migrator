from pathlib import Path
from src.matcher import NeteaseMatcher, normalize_text, score_candidate
from src.models import KugouTrack, NeteaseCandidate


def test_normalize_traditional_to_simplified():
    assert normalize_text("愛在西元前") == normalize_text("爱在西元前")
    assert normalize_text("曖昧") == normalize_text("暧昧")


def test_score_penalizes_live_and_instrumental_for_studio_track():
    kg = KugouTrack("H1", "孙燕姿 - 开始懂了", "开始懂了", ["孙燕姿"], "", 271542)
    studio = NeteaseCandidate(1, "开始懂了", ["孙燕姿"], "我要的幸福", 271000, fee=1, st=0, score=0, reason="")
    live = NeteaseCandidate(2, "开始懂了 (Live)", ["孙燕姿"], "演唱会", 290000, fee=0, st=0, score=0, reason="")
    inst = NeteaseCandidate(3, "开始懂了 (伴奏)", ["孙燕姿"], "", 271000, fee=0, st=0, score=0, reason="")

    s_studio, _ = score_candidate(kg, studio)
    s_live, _ = score_candidate(kg, live)
    s_inst, _ = score_candidate(kg, inst)
    assert s_studio >= 85.0
    assert s_live < 80.0
    assert s_inst < 60.0


def test_vip_is_auto_matched_but_grey_no_copyright_goes_to_review(tmp_path: Path):
    kg = KugouTrack("H2", "郑中基 - 闭目入神", "闭目入神", ["郑中基"], "", 216137)
    vip_cand = NeteaseCandidate(10, "闭目入神", ["郑中基"], "Before After", 216000, fee=1, st=0, score=0, reason="")
    grey_cand = NeteaseCandidate(11, "闭目入神", ["郑中基"], "Before After", 216000, fee=0, st=-200, score=0, reason="")

    m_vip = NeteaseMatcher(tmp_path / "c1.json", search_fn=lambda q, limit: [vip_cand])
    assert m_vip.match_track(kg).status == "auto_match"

    m_grey = NeteaseMatcher(tmp_path / "c2.json", search_fn=lambda q, limit: [grey_cand])
    assert m_grey.match_track(kg).status == "needs_review"


def test_allow_live_fallback_accepts_same_artist_live_only_when_no_studio(tmp_path: Path):
    kg = KugouTrack("H3", "陈奕迅 - 天下无双", "天下无双", ["陈奕迅"], "", 260000)
    live_cand = NeteaseCandidate(20, "天下无双 (Live)", ["陈奕迅"], "演唱会", 265000, fee=1, st=0, score=0, reason="")
    cover_cand = NeteaseCandidate(21, "天下无双 (翻唱)", ["别人"], "", 260000, fee=0, st=0, score=0, reason="")

    m_live = NeteaseMatcher(
        tmp_path / "c3.json",
        search_fn=lambda q, limit: [live_cand],
        allow_live_fallback=True,
    )
    res_live = m_live.match_track(kg)
    assert res_live.status == "auto_match"
    assert res_live.best is not None and res_live.best.song_id == 20

    m_cover = NeteaseMatcher(
        tmp_path / "c4.json",
        search_fn=lambda q, limit: [cover_cand],
        allow_live_fallback=True,
    )
    assert m_cover.match_track(kg).status == "needs_review"

