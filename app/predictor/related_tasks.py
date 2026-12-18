"""関連タスクの提案（TODO登録時）。

1. 登録した TODO の業務から、業務マップの「関連タスク」を取り出す
2. 次のものを取り除く
   - そのユーザーの未完了 TODO に同じタイトルがあるもの
   - そのユーザーが過去に［不要］を押したもの
3. 準備とフォローアップが交互になるように並べ、最大3件を返す
"""
from itertools import zip_longest

from ..extensions import db
from ..models import Suggestion, Todo
from .estimator import normalize

MAX_RELATED_TASKS = 3


def open_todo_titles(user_id):
    """未完了 TODO のタイトル（表記ゆれをそろえたもの）の集合。"""
    titles = db.session.execute(
        db.select(Todo.title).filter_by(user_id=user_id, is_done=False)
    ).scalars()
    return {normalize(t) for t in titles}


def dismissed_titles(user_id, kind, since=None):
    """［不要］［興味なし］を押した提案のタイトルの集合。since を渡すとそれ以降のものだけ。"""
    query = db.select(Suggestion.title).filter_by(
        user_id=user_id, kind=kind, status=Suggestion.DISMISSED)
    if since is not None:
        query = query.filter(Suggestion.responded_at >= since)
    return {normalize(t) for t in db.session.execute(query).scalars()}


def related_tasks_for(user_id, work_item, limit=MAX_RELATED_TASKS):
    """業務の関連タスクから、提案するものを選んで返す（WorkItemTask のリスト）。"""
    if work_item is None or not work_item.is_active:
        return []
    exclude = open_todo_titles(user_id) | dismissed_titles(user_id, Suggestion.KIND_RELATED_TASK)
    candidates = [t for t in work_item.tasks if normalize(t.title) not in exclude]

    prep = [t for t in candidates if t.type == "準備"]
    follow = [t for t in candidates if t.type != "準備"]
    ordered = [t for pair in zip_longest(prep, follow) for t in pair if t is not None]
    return ordered[:limit]


def record_related_tasks(user_id, work_item):
    """関連タスクを選び、表示した記録（Suggestion）を作って返す。commit は呼び出し側で行う。"""
    suggestions = []
    for task in related_tasks_for(user_id, work_item):
        s = Suggestion(
            user_id=user_id,
            kind=Suggestion.KIND_RELATED_TASK,
            mechanism=task.type,
            work_item_id=work_item.id,
            title=task.title,
            reason=f"「{work_item.name}」でよく必要になるタスクです",
            score=0,
            source="rule",
        )
        db.session.add(s)
        suggestions.append(s)
    return suggestions
