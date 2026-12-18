"""TODO のタイトルから、いちばん近い業務を推定する。

1. タイトルを Janome で単語に分け、名詞（と、続けて並んだ名詞をつなげた言葉）を取り出す
2. 業務マップの各業務の「キーワード」と照らし合わせて点数をつける
   - キーワードがタイトルにそのまま含まれる … キーワードの文字数（2〜8点）
   - そのまま含まれるものがないとき、タイトルの名詞がキーワードの一部になっている（例：「契約」と「契約書」） … 1点
3. 点数がいちばん高い業務を返す（同点なら業務マップで先に書いた業務）。0点なら「その他」（None）
"""
import unicodedata
from dataclasses import dataclass, field
from functools import lru_cache

from janome.tokenizer import Tokenizer

from ..extensions import db
from ..models import WorkItem

# 推定に使わない名詞の種類（「こと」「それ」「3」など）
_SKIP_NOUN_TYPES = {"非自立", "代名詞", "数"}


@lru_cache(maxsize=1)
def _tokenizer():
    # 辞書の読み込みに少し時間がかかるので、1回だけ作って使い回す
    return Tokenizer()


def normalize(text):
    """全角・半角や大文字・小文字の違いをそろえる（ＰＣ → pc）。"""
    return unicodedata.normalize("NFKC", text or "").lower().strip()


def extract_nouns(text):
    """名詞と、続けて並んだ名詞をつなげた言葉（請求＋書 → 請求書）を返す。"""
    words = []
    run = []
    for token in _tokenizer().tokenize(normalize(text)):
        pos = token.part_of_speech.split(",")
        if pos[0] == "名詞" and pos[1] not in _SKIP_NOUN_TYPES:
            run.append(token.surface)
            words.append(token.surface)
        else:
            if len(run) > 1:
                words.append("".join(run))
            run = []
    if len(run) > 1:
        words.append("".join(run))
    return words


@dataclass
class Estimate:
    work_item: WorkItem
    score: int
    matched: list = field(default_factory=list)  # 当たったキーワード


FULL_MATCH_MAX = 8  # そのまま含まれるキーワードの点数の上限（長い＝具体的な言葉ほど高い）


def score_keywords(title, nouns, keywords):
    """1つの業務のキーワードに対する点数と、当たったキーワードを返す。

    - キーワードがタイトルにそのまま含まれる … キーワードの文字数（2〜8点）
    - そのまま含まれるキーワードが1つもないときだけ、名詞がキーワードの一部になっていれば 1点
      （「顧客」が「顧客リスト」「顧客情報」…の一部、のように部分一致が重なって点数が増えすぎないように）
    """
    score = 0
    matched = []
    partial = None
    for keyword in keywords:
        k = normalize(keyword)
        if not k:
            continue
        if k in title:
            score += min(max(len(k), 2), FULL_MATCH_MAX)
            matched.append(keyword)
        elif partial is None and any(len(n) >= 2 and n in k for n in nouns):
            partial = keyword
    if score == 0 and partial is not None:
        return 1, [partial]
    return score, matched


def estimate(title, work_items=None):
    """タイトルにいちばん近い業務を Estimate で返す。見つからなければ None。"""
    text = normalize(title)
    if not text:
        return None
    if work_items is None:
        work_items = db.session.execute(
            db.select(WorkItem).filter_by(is_active=True).order_by(WorkItem.sort_order)
        ).scalars().all()
    nouns = extract_nouns(text)

    best = None
    for item in work_items:
        score, matched = score_keywords(text, nouns, item.keywords or [])
        if score > 0 and (best is None or score > best.score):
            best = Estimate(item, score, matched)
    return best
