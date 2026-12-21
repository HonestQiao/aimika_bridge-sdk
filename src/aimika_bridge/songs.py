"""自带的小曲子（RTTTL）。``aimika_bridge play 小星星``，或者 ``aimika_bridge.speaker.play("小星星")``。"""

# RTTTL：时值写在音名前面，八度写在音名后面。2g5 = 二分音符的 G5，8g = 八分音符，e5. = 附点四分音符的 E5，p = 休止
_TWINKLE = ("twinkle:d=4,o=6,b=100:c,c,g5,g5,a5,a5,2g5,2f5,f5,e5,e5,d5,d5,c,"
            "2g5,g5,f5,f5,e5,e5,d5,2g5,g5,f5,f5,e5,e5,d5,"
            "c,c,g5,g5,a5,a5,2g5,2f5,f5,e5,e5,d5,d5,c")
_FRERE = ("frere:d=4,o=5,b=108:c,d,e,c,c,d,e,c,e,f,2g,e,f,2g,"
          "8g,8a,8g,8f,e,c,8g,8a,8g,8f,e,c,c,g4,2c,c,g4,2c")
_ODE = "ode:d=4,o=5,b=112:e,e,f,g,g,f,e,d,c,c,d,e,e5.,8d,2d,e,e,f,g,g,f,e,d,c,c,d,e,d5.,8c,2c"
_BIRTHDAY = ("birthday:d=4,o=4,b=120:2p,8g,8g,a,g,c5,2b,p,2p,8g,8g,a,g,d5,2c5,p,"
             "2p,8g,8g,g5,e5,c5,b4.,8a,f5,f5,e5,c5,d5,2c5")

SONGS = {"小星星": _TWINKLE, "两只老虎": _FRERE, "欢乐颂": _ODE, "生日歌": _BIRTHDAY}
ALIASES = {"twinkle": "小星星", "star": "小星星", "frere": "两只老虎", "ode": "欢乐颂", "birthday": "生日歌"}


def lookup(name: str) -> str:
    """歌名（中文名或英文别名）→ RTTTL 文本；名字里带冒号就当它本来就是 RTTTL。"""
    key = name.strip()
    if ":" in key:
        return key
    if key in SONGS:
        return SONGS[key]
    if key.lower() in ALIASES:
        return SONGS[ALIASES[key.lower()]]
    raise KeyError(f"没有叫 {name!r} 的曲子，自带的有：{'、'.join(SONGS)}")
