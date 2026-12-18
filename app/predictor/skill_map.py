"""スキルマップ：完了した TODO から、業務とスキルの経験回数を数える。

- 業務の経験回数 ＝ その業務に結びついた TODO を完了した回数
- スキルの経験回数 ＝ そのスキルを使う業務の経験回数の合計
- レベルは経験回数で決める（しきい値は設定 SKILL_LEVELS で変えられる）
"""
from dataclasses import dataclass, field

from ..extensions import db
from ..models import Field, Skill, Todo, WorkItem

# （この回数以上, 表示）。多い順に書く
DEFAULT_SKILL_LEVELS = ((10, "得意"), (5, "慣れている"), (1, "経験あり"))


def level_label(count, levels=DEFAULT_SKILL_LEVELS):
    for threshold, label in levels:
        if count >= threshold:
            return label
    return "未経験"


def work_counts(user_id):
    """{業務ID: 完了した回数}。"その他" の TODO は数えない。"""
    rows = db.session.execute(
        db.select(Todo.work_item_id, db.func.count())
        .filter(Todo.user_id == user_id, Todo.is_done.is_(True), Todo.work_item_id.is_not(None))
        .group_by(Todo.work_item_id)
    ).all()
    return {work_item_id: count for work_item_id, count in rows}


def skill_counts(counts, items_by_id):
    """{スキルID: 経験回数} を、業務の経験回数から計算する。"""
    result = {}
    for work_item_id, count in counts.items():
        item = items_by_id.get(work_item_id)
        if item is None:
            continue
        for skill in item.skills:
            result[skill.id] = result.get(skill.id, 0) + count
    return result


@dataclass
class SkillStat:
    name: str
    count: int
    label: str
    bar: int  # 0〜10（棒の長さ）


@dataclass
class WorkStat:
    item: WorkItem
    count: int
    label: str


@dataclass
class FieldStat:
    name: str
    items: list = field(default_factory=list)


@dataclass
class SkillMap:
    skills: list  # SkillStat（経験したスキルだけ、多い順）
    fields: list  # FieldStat（経験した業務がある分野だけ）
    work_counts: dict  # {業務ID: 回数}
    skill_counts: dict  # {スキルID: 回数}
    total_done: int  # 業務に結びついた完了 TODO の数

    @property
    def is_empty(self):
        return self.total_done == 0


def build_skill_map(user_id, levels=DEFAULT_SKILL_LEVELS):
    counts = work_counts(user_id)
    items = db.session.execute(db.select(WorkItem)).scalars().all()
    items_by_id = {w.id: w for w in items}
    s_counts = skill_counts(counts, items_by_id)

    all_skills = db.session.execute(db.select(Skill).order_by(Skill.sort_order)).scalars().all()
    skills = [
        SkillStat(s.name, s_counts[s.id], level_label(s_counts[s.id], levels), min(s_counts[s.id], 10))
        for s in all_skills if s.id in s_counts
    ]
    skills.sort(key=lambda s: -s.count)  # 回数の多い順（同じ回数なら業務マップの順）

    fields = []
    all_fields = db.session.execute(db.select(Field).order_by(Field.sort_order)).scalars().all()
    for f in all_fields:
        f_items = sorted((w for w in items if w.field_id == f.id), key=lambda w: w.sort_order)
        if not any(w.id in counts for w in f_items):
            continue
        stat = FieldStat(f.name)
        for w in f_items:
            c = counts.get(w.id, 0)
            # 業務マップから外れた業務は、経験がある場合だけ表示する
            if w.is_active or c:
                stat.items.append(WorkStat(w, c, level_label(c, levels)))
        fields.append(stat)

    return SkillMap(skills, fields, counts, s_counts, sum(counts.values()))
