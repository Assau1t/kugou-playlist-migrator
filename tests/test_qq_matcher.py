from src.qq_matcher import parse_qq_song_item


def test_parse_qq_song_item_vip_playable_vs_grey():
    vip_item = {
        "id": 97773,
        "mid": "0039MnYb0qxYhV",
        "name": "晴天",
        "singer": [{"name": "周杰伦"}],
        "album": {"name": "叶惠美"},
        "interval": 269,
        "pay": {"pay_play": 1},
        "action": {"switch": 636803},
    }
    c_vip = parse_qq_song_item(vip_item)
    assert c_vip.song_id == 97773
    assert c_vip.song_mid == "0039MnYb0qxYhV"
    assert c_vip.artists == ["周杰伦"]
    assert c_vip.duration_ms == 269000
    assert c_vip.fee == 1 and c_vip.st == 0

    grey_item = dict(vip_item, action={"switch": 0})
    c_grey = parse_qq_song_item(grey_item)
    assert c_grey.st < 0
