"""仕事の提案（こういう仕事もできるんじゃない？）。設計書 第11章。

1. 9つの仕組みで候補を集める
   0 はじめの一歩 … 完了した TODO がまだない → 「基本」の業務
                    （興味のある分野 → 登録した TODO に多い分野 → ほかの分野 の順）
   1 発展         … 経験した業務から「発展」の関係でつながる、未経験の業務
   2 応用         … 経験したことのない分野の業務のうち、自分のスキルを使うもの
   3 組み合わせ   … 必要なスキル（2つ以上）をすべて経験している、未経験の業務
   4 改善         … 同じタイトルの TODO を最近何度も登録している → テンプレート化・手順書化
   5 レベルアップ … 同じ業務を何度も完了している → 教える・チェックする側へ
   6 チームから学ぶ … 経験を公開しているメンバーに経験者がいる、未経験の業務
   7 関連         … 経験した業務・取り組み中の業務と「関連」の関係でつながる、未経験の業務
   8 視野を広げる … まだ経験のない分野の「基本」の業務（ほかの提案が少ないときの補い）
2. 取り除く：経験済みの業務／未完了 TODO と同じもの／最近［興味なし］を押したもの
3. 点数をつけ、同じ仕組みは最大2件として最大5件を選ぶ。5件に足りなければ、残りの候補から点数順に補う
"""
from collections import Counter, defaultdict
from datetime import timedelta

from ..extensions import db
from ..models import Field, Suggestion, Todo, User, UserInterest, WorkItem, WorkItemRelation, utcnow
from .base import Idea
from .estimator import normalize
from .related_tasks import dismissed_titles, open_todo_titles
from .skill_map import DEFAULT_SKILL_LEVELS, level_label, skill_counts, work_counts

FIRST_STEP = "はじめの一歩"
GROWTH = "発展"
APPLY = "応用"
COMBINE = "組み合わせ"
IMPROVE = "改善"
LEVEL_UP = "レベルアップ"
TEAM = "チームから学ぶ"
RELATED = "関連"
BROADEN = "視野を広げる"

# 点数の配分などの初期値（設定 WORK_IDEA_SETTINGS で上書きできる）
DEFAULT_SETTINGS = {
    "base_scores": {GROWTH: 3, COMBINE: 3, APPLY: 2, IMPROVE: 2, LEVEL_UP: 2, FIRST_STEP: 2,
                    RELATED: 2.5, TEAM: 1, BROADEN: 1},
    "skill_overlap_max": 5,  # 必要なスキルをすべて経験していると +5
    "interest_bonus": 3,  # 興味のある分野
    "team_bonus": 1,  # チームに経験者がいる
    "max_ideas": 5,
    "max_per_mechanism": 2,
    "dismiss_days": 90,  # ［興味なし］を押した提案を出さない日数
    "improve_days": 60,  # 改善：この日数のうちに
    "improve_min_repeats": 3,  # 改善：同じタイトルをこの回数以上登録したら
    "level_up_min": 10,  # レベルアップ：同じ業務をこの回数以上完了したら
    "team_min": 3,  # チーム：この回数以上経験したメンバーがいたら
}


def work_title(item):
    return f"{item.name}に挑戦する"


class _Context:
    """提案を作るのに使うデータをまとめて読み込む。"""

    def __init__(self, user, settings, levels):
        self.user = user
        self.settings = settings
        self.levels = levels
        self.all_items = db.session.execute(db.select(WorkItem)).scalars().all()
        self.items_by_id = {w.id: w for w in self.all_items}
        self.active_items = sorted((w for w in self.all_items if w.is_active), key=lambda w: w.sort_order)
        self.counts = work_counts(user.id)
        self.skill_counts = skill_counts(self.counts, self.items_by_id)
        self.experienced_fields = {
            self.items_by_id[i].field_id for i in self.counts if i in self.items_by_id
        }
        self.interest_field_ids = set(db.session.execute(
            db.select(UserInterest.field_id).filter_by(user_id=user.id)
        ).scalars())
        # 取り組み中（未完了の TODO がある）の業務
        self.in_progress_ids = set(db.session.execute(
            db.select(Todo.work_item_id).filter(
                Todo.user_id == user.id, Todo.is_done.is_(False), Todo.work_item_id.is_not(None))
        ).scalars())
        # 登録した TODO（完了・未完了とも）が多い分野
        self.todo_field_counts = Counter()
        for work_item_id in db.session.execute(
            db.select(Todo.work_item_id).filter(Todo.user_id == user.id, Todo.work_item_id.is_not(None))
        ).scalars():
            if work_item_id in self.items_by_id:
                self.todo_field_counts[self.items_by_id[work_item_id].field_id] += 1
        self.fields = db.session.execute(
            db.select(Field).filter_by(is_active=True).order_by(Field.sort_order)
        ).scalars().all()
        self.team = self._team_experience()

    def rotated_fields(self, fields):
        """日によって分野の順番を変える（毎日同じ分野ばかりを見せないように）。"""
        if not fields:
            return []
        shift = (utcnow().date().toordinal() + self.user.id) % len(fields)
        return fields[shift:] + fields[:shift]

    def _team_experience(self):
        """{業務ID: [経験を公開しているメンバーの表示名, ...]}（経験回数が多い順）。"""
        rows = db.session.execute(
            db.select(Todo.work_item_id, User.display_name, db.func.count())
            .join(User, User.id == Todo.user_id)
            .filter(User.id != self.user.id, User.share_experience.is_(True),
                    Todo.is_done.is_(True), Todo.work_item_id.is_not(None))
            .group_by(Todo.work_item_id, User.id)
            .having(db.func.count() >= self.settings["team_min"])
            .order_by(db.func.count().desc())
        ).all()
        team = defaultdict(list)
        for work_item_id, name, _ in rows:
            team[work_item_id].append(name)
        return team

    def untried(self, item):
        return item.is_active and item.id not in self.counts


# ---------------------------------------------------------------------------
# 9つの仕組み
# ---------------------------------------------------------------------------

def _basics_by_field(ctx, fields, mechanism, reason_of):
    """分野を順番に1件ずつ回りながら、未経験の「基本」の業務を集める（同じ分野ばかりにならないように）。"""
    per_field = [
        [w for w in ctx.active_items if w.field_id == f.id and w.level == "基本" and ctx.untried(w)]
        for f in fields
    ]
    ideas = []
    for row in range(max((len(p) for p in per_field), default=0)):
        for f, items in zip(fields, per_field):
            if row < len(items):
                ideas.append(Idea(mechanism, work_title(items[row]), reason_of(f), items[row]))
    return ideas


def _first_step(ctx):
    if ctx.counts:
        return []
    interest = [f for f in ctx.fields if f.id in ctx.interest_field_ids]
    from_todos = sorted(
        (f for f in ctx.fields if f.id in ctx.todo_field_counts and f not in interest),
        key=lambda f: -ctx.todo_field_counts[f.id])
    others = ctx.rotated_fields([f for f in ctx.fields if f not in interest and f not in from_todos])

    def reason_of(f):
        if f in interest:
            return f"興味のある分野（{f.name}）の基本業務です"
        if f in from_todos:
            return f"登録したTODOに多い分野（{f.name}）の基本業務です"
        return f"{f.name}の基本業務です。まずはここから始めてみませんか"

    # 興味のある分野 → TODO に多い分野 → ほかの分野 の順に並べる（点数が同じなら先のものが上に来る）
    return (_basics_by_field(ctx, interest, FIRST_STEP, reason_of)
            + _basics_by_field(ctx, from_todos, FIRST_STEP, reason_of)
            + _basics_by_field(ctx, others, FIRST_STEP, reason_of))


def _related(ctx):
    """経験した業務・取り組み中の業務と「関連」でつながる、未経験の業務。関連は向きを問わない。"""
    sources = set(ctx.counts) | ctx.in_progress_ids
    if not sources:
        return []
    relations = db.session.execute(
        db.select(WorkItemRelation).filter(WorkItemRelation.type == "関連")
    ).scalars().all()
    ideas = []
    for r in relations:
        for src_id, dst_id in ((r.from_id, r.to_id), (r.to_id, r.from_id)):
            src, dst = ctx.items_by_id.get(src_id), ctx.items_by_id.get(dst_id)
            if src_id not in sources or not src or not dst or not ctx.untried(dst):
                continue
            if src_id in ctx.counts:
                reason = f"経験した「{src.name}」と関係の深い業務です"
            else:
                reason = f"取り組み中の「{src.name}」と関係の深い業務です"
            ideas.append(Idea(RELATED, work_title(dst), reason, dst))
    return ideas


def _broaden(ctx):
    """まだ経験のない分野の「基本」の業務。経験が増えても、提案が少なくならないようにする。"""
    if not ctx.counts:
        return []  # まだ何も完了していないときは「はじめの一歩」が同じ役目をする
    fields = ctx.rotated_fields([f for f in ctx.fields if f.id not in ctx.experienced_fields])
    return _basics_by_field(
        ctx, fields, BROADEN, lambda f: f"まだ経験のない分野（{f.name}）の基本業務です。視野を広げてみませんか")


def _growth(ctx):
    if not ctx.counts:
        return []
    relations = db.session.execute(
        db.select(WorkItemRelation).filter(
            WorkItemRelation.type == "発展", WorkItemRelation.from_id.in_(list(ctx.counts)))
    ).scalars().all()
    ideas = []
    for r in relations:
        src, dst = ctx.items_by_id.get(r.from_id), ctx.items_by_id.get(r.to_id)
        if src and dst and ctx.untried(dst):
            ideas.append(Idea(GROWTH, work_title(dst), f"{src.name}を{ctx.counts[src.id]}回経験しています", dst))
    return ideas


def _apply(ctx):
    ideas = []
    for w in ctx.active_items:
        if not ctx.untried(w) or w.field_id in ctx.experienced_fields:
            continue
        used = [s for s in w.skills if s.id in ctx.skill_counts]
        if not used:
            continue
        best = max(used, key=lambda s: ctx.skill_counts[s.id])
        label = level_label(ctx.skill_counts[best.id], ctx.levels)
        ideas.append(Idea(APPLY, work_title(w), f"{best.name}（{label}）を使う業務です", w))
    return ideas


def _combine(ctx):
    ideas = []
    for w in ctx.active_items:
        if not ctx.untried(w) or len(w.skills) < 2:
            continue
        if all(s.id in ctx.skill_counts for s in w.skills):
            names = [s.name for s in w.skills]
            joined = "、".join(names[:-1]) + "と" + names[-1]
            ideas.append(Idea(COMBINE, work_title(w), f"{joined}をすべて経験しています" if len(names) > 2
                              else f"{joined}の両方を経験しています", w))
    return ideas


def _improve(ctx):
    since = utcnow() - timedelta(days=ctx.settings["improve_days"])
    todos = db.session.execute(
        db.select(Todo).filter(Todo.user_id == ctx.user.id, Todo.created_at >= since)
        .order_by(Todo.created_at)
    ).scalars().all()
    groups = defaultdict(list)
    for t in todos:
        groups[normalize(t.title)].append(t)

    ideas = []
    for group in groups.values():
        if len(group) < ctx.settings["improve_min_repeats"]:
            continue
        title = group[-1].title  # いちばん新しい書き方
        work_ids = Counter(t.work_item_id for t in group if t.work_item_id)
        item = ctx.items_by_id.get(work_ids.most_common(1)[0][0]) if work_ids else None
        reason = f"「{title}」を{len(group)}回登録しています"
        ideas.append(Idea(IMPROVE, f"「{title}」のテンプレートを作る", reason, item))
        ideas.append(Idea(IMPROVE, f"「{title}」の手順書をまとめる", reason, item))
    return ideas


def _level_up(ctx):
    ideas = []
    for work_item_id, count in sorted(ctx.counts.items(), key=lambda kv: -kv[1]):
        item = ctx.items_by_id.get(work_item_id)
        if item is None or count < ctx.settings["level_up_min"]:
            continue
        reason = f"{item.name}を{count}回経験しています"
        ideas.append(Idea(LEVEL_UP, f"{item.name}のやり方を後輩に教える", reason, item))
        ideas.append(Idea(LEVEL_UP, f"{item.name}のチェック担当を引き受ける", reason, item))
    return ideas


def _team(ctx):
    ideas = []
    for w in ctx.active_items:
        names = ctx.team.get(w.id)
        if names and ctx.untried(w):
            who = "、".join(f"{n}さん" for n in names[:2])
            ideas.append(Idea(TEAM, work_title(w), f"{who}が経験豊富です。教わってみては？", w))
    return ideas


MECHANISMS = (_first_step, _growth, _apply, _combine, _improve, _level_up, _team, _related, _broaden)


# ---------------------------------------------------------------------------
# 選び方
# ---------------------------------------------------------------------------

def _score(ctx, idea):
    s = ctx.settings
    score = s["base_scores"].get(idea.mechanism, 1)
    w = idea.work_item
    if w is not None:
        if w.skills:
            known = sum(1 for sk in w.skills if sk.id in ctx.skill_counts)
            score += s["skill_overlap_max"] * known / len(w.skills)
        if w.field_id in ctx.interest_field_ids:
            score += s["interest_bonus"]
        if w.id in ctx.team:
            score += s["team_bonus"]
    return round(score, 2)


def generate_ideas(user, settings=None, levels=DEFAULT_SKILL_LEVELS):
    """ユーザーへの仕事の提案を、点数の高い順に返す（Idea のリスト）。DB には書き込まない。"""
    settings = {**DEFAULT_SETTINGS, **(settings or {})}
    ctx = _Context(user, settings, levels)

    open_titles = open_todo_titles(user.id)
    open_work_ids = ctx.in_progress_ids
    since = utcnow() - timedelta(days=settings["dismiss_days"])
    dismissed = dismissed_titles(user.id, Suggestion.KIND_WORK_IDEA, since=since)

    best = {}  # タイトルごとに、点数のいちばん高い提案だけ残す
    for mechanism in MECHANISMS:
        for idea in mechanism(ctx):
            key = normalize(idea.title)
            if key in open_titles or key in dismissed:
                continue
            # 業務に挑戦する提案は、その業務の TODO がすでに未完了にあれば出さない
            if idea.mechanism not in (IMPROVE, LEVEL_UP) and idea.work_item and idea.work_item.id in open_work_ids:
                continue
            idea.score = _score(ctx, idea)
            if key not in best or idea.score > best[key].score:
                best[key] = idea

    ranked = sorted(best.values(), key=lambda i: -i.score)  # 同点なら集めた順
    limit = settings["max_ideas"]
    chosen = []
    leftover = []
    per_mechanism = Counter()
    # 1回目：いろいろな種類の提案が並ぶよう、同じ仕組みは max_per_mechanism 件まで
    for idea in ranked:
        if len(chosen) >= limit:
            break
        if per_mechanism[idea.mechanism] >= settings["max_per_mechanism"]:
            leftover.append(idea)
            continue
        chosen.append(idea)
        per_mechanism[idea.mechanism] += 1
    # 2回目：それでも足りなければ、残りの候補から点数順に補う（いつも max_ideas 件出るように）
    if len(chosen) < limit:
        chosen += leftover[:limit - len(chosen)]
        chosen.sort(key=lambda i: -i.score)
    return chosen


def record_ideas(user_id, ideas):
    """表示する提案を記録して Suggestion のリストを返す。

    まだ回答していない同じタイトルの記録があれば、新しく作らずにそれを使う（再表示で記録が増えないように）。
    """
    existing = {
        normalize(s.title): s
        for s in db.session.execute(
            db.select(Suggestion).filter_by(
                user_id=user_id, kind=Suggestion.KIND_WORK_IDEA, status=Suggestion.SHOWN)
        ).scalars()
    }
    result = []
    for idea in ideas:
        s = existing.get(normalize(idea.title))
        if s is None:
            s = Suggestion(user_id=user_id, kind=Suggestion.KIND_WORK_IDEA, title=idea.title)
            db.session.add(s)
        s.mechanism = idea.mechanism
        s.work_item_id = idea.work_item.id if idea.work_item else None
        s.reason = idea.reason
        s.score = idea.score
        s.source = idea.source
        result.append(s)
    db.session.commit()
    return result
