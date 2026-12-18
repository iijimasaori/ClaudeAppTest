"""その年の干支（十二支）。達成率のバーの上を走る動物に使う。

イラストは app/templates/_zodiac.html にある。1月1日（日本時間）に次の動物へ変わる。
"""

# 子年から順番に (イラストの名前, 十二支, 読み)
ZODIAC = (
    ("rat", "子", "ねずみ"),
    ("ox", "丑", "うし"),
    ("tiger", "寅", "とら"),
    ("rabbit", "卯", "うさぎ"),
    ("dragon", "辰", "たつ"),
    ("snake", "巳", "へび"),
    ("horse", "午", "うま"),
    ("sheep", "未", "ひつじ"),
    ("monkey", "申", "さる"),
    ("rooster", "酉", "とり"),
    ("dog", "戌", "いぬ"),
    ("boar", "亥", "いのしし"),
)


def zodiac_of(year):
    """西暦の年から干支を返す（2026年＝午、2027年＝未）。"""
    key, kanji, name = ZODIAC[(year - 4) % 12]  # 西暦4年が子年
    return {"key": key, "kanji": kanji, "name": name, "label": f"{year}年の干支：{kanji}（{name}）"}
