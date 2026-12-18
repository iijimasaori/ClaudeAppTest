"""TODOの登録・一覧・編集・削除・完了と、週のタスク（カレンダー表示）。"""
from datetime import date, datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo

from flask import (Blueprint, abort, current_app, flash, jsonify, redirect, render_template, request,
                   session, url_for)
from flask_login import current_user, login_required

from .auth import _safe_next_url
from .extensions import db
from .forms import TodoForm
from .models import Field, Suggestion, Todo, WorkItem
from .predictor.estimator import estimate
from .predictor.related_tasks import record_related_tasks
from .zodiac import zodiac_of

bp = Blueprint("todos", __name__)

AUTO = "auto"  # 業務の選択欄：「自動で判定」
OTHER = "other"  # 業務の選択欄：「その他」
RELATED_SESSION_KEY = "related_suggestion_ids"  # 表示中の関連タスクの提案


def today():
    """アプリのタイムゾーン（日本時間）での今日の日付。"""
    return datetime.now(ZoneInfo(current_app.config["APP_TIMEZONE"])).date()


def get_own_todo(todo_id):
    """自分のTODOだけを取り出す。他人のTODOや存在しないTODOは「見つからない」にする。"""
    todo = db.session.get(Todo, todo_id)
    if todo is None or todo.user_id != current_user.id:
        abort(404)
    return todo


@bp.app_template_filter("local_datetime")
def local_datetime(value):
    """保存しているUTCの日時を、日本時間の「年/月/日 時:分」で表示する。"""
    if value is None:
        return ""
    tz = ZoneInfo(current_app.config["APP_TIMEZONE"])
    return value.replace(tzinfo=timezone.utc).astimezone(tz).strftime("%Y/%m/%d %H:%M")


# ---------------------------------------------------------------------------
# 業務の選択欄
# ---------------------------------------------------------------------------

def work_item_groups(current_item=None):
    """選択欄に出す業務を、分野ごとにまとめて返す。[(分野名, [業務, ...]), ...]

    current_item … 編集中の TODO の業務。業務マップから外れた業務でも選択肢に残す。
    """
    fields = db.session.execute(
        db.select(Field).filter_by(is_active=True).order_by(Field.sort_order)
    ).scalars().all()
    groups = []
    for f in fields:
        items = [w for w in sorted(f.work_items, key=lambda w: w.sort_order) if w.is_active]
        if current_item is not None and current_item.field_id == f.id and current_item not in items:
            items.append(current_item)
        if items:
            groups.append((f.name, items))
    return groups


def _selected_item(value, allowed_ids=()):
    """選択欄の値（業務ID）を WorkItem にする。使える業務でなければ None。"""
    if not (value or "").isdigit():
        return None
    item = db.session.get(WorkItem, int(value))
    if item is None or not (item.is_active or item.id in allowed_ids):
        return None
    return item


def resolve_work_item_for_new(value, title):
    """登録時の業務を決める。(業務ID または None, ユーザーが推定と違う業務を選んだか) を返す。"""
    guess = estimate(title)
    guess_id = guess.work_item.id if guess else None
    if value == OTHER:
        return None, guess_id is not None
    item = _selected_item(value)
    if item is not None:
        return item.id, item.id != guess_id
    return guess_id, False  # 「自動で判定」、または値がないとき


# ---------------------------------------------------------------------------
# 画面
# ---------------------------------------------------------------------------

@bp.route("/")
@login_required
def index():
    form = TodoForm()
    open_todos = db.session.execute(
        db.select(Todo)
        .filter_by(user_id=current_user.id, is_done=False)
        # 期限が近い順。期限なしは最後、同じ条件なら新しく登録した順
        .order_by(Todo.due_date.is_(None), Todo.due_date, Todo.created_at.desc())
    ).scalars().all()
    done_todos = db.session.execute(
        db.select(Todo)
        .filter_by(user_id=current_user.id, is_done=True)
        .order_by(Todo.completed_at.desc())
    ).scalars().all()
    return render_template(
        "todos/index.html",
        form=form,
        open_todos=open_todos,
        open_groups=group_open_todos(open_todos, today()),
        done_todos=done_todos,
        today=today(),
        work_item_groups=work_item_groups(),
        related=pending_related_suggestions(),
        progress=progress_summary(current_user.id),
        zodiac=zodiac_of(today().year),
    )


# 未完了 TODO のまとめ方：(キー, 見出し, 最初から開いておくか)
OPEN_GROUPS = (
    ("overdue", "期限切れ", True),
    ("today", "今日", True),
    ("this_week", "今週", True),
    ("later", "来週以降", False),
    ("no_due", "期限なし", False),
)


def group_open_todos(todos, current):
    """未完了の TODO を期限ごとにまとめる。TODO のないまとまりは返さない。

    今週 … 明日から今週の日曜日まで。来週以降 … 来週の月曜日から。
    """
    week_end = week_start_of(current) + timedelta(days=6)

    def key_of(todo):
        if todo.due_date is None:
            return "no_due"
        if todo.due_date < current:
            return "overdue"
        if todo.due_date == current:
            return "today"
        if todo.due_date <= week_end:
            return "this_week"
        return "later"

    buckets = {key: [] for key, _, _ in OPEN_GROUPS}
    for todo in todos:  # 並び順（期限が近い順）はそのまま保つ
        buckets[key_of(todo)].append(todo)
    groups = [
        {"key": key, "label": label, "open": is_open, "todos": buckets[key]}
        for key, label, is_open in OPEN_GROUPS if buckets[key]
    ]
    # 開いているまとまりが1つもないとき（来週以降・期限なしだけ）は、最初のまとまりを開く
    if groups and not any(g["open"] for g in groups):
        groups[0]["open"] = True
    return groups


def _rate(done, total):
    """達成率（%、整数）。対象がなければ None。"""
    return round(done * 100 / total) if total else None


def progress_summary(user_id):
    """トップページに出す達成率（今日・今週）。

    「週のタスク」と同じ数え方：期限がその日（週）の TODO と、
    期限なしでその日（週）に完了した TODO が対象。
    """
    current = today()
    start = week_start_of(current)
    days = week_todos(user_id, start)
    today_todos = days[(current - start).days]
    week_list = [t for d in days for t in d]

    def item(label, todos, links_to_week=False):
        total, done = len(todos), sum(1 for t in todos if t.is_done)
        return {"label": label, "done": done, "total": total, "rate": _rate(done, total),
                "links_to_week": links_to_week}

    return [
        item("今日", today_todos),
        item("今週", week_list, links_to_week=True),
    ]


def pending_related_suggestions():
    """直前に登録した TODO の関連タスクのうち、まだ回答していないもの。"""
    ids = session.get(RELATED_SESSION_KEY) or []
    if not ids:
        return []
    suggestions = db.session.execute(
        db.select(Suggestion)
        .filter(Suggestion.id.in_(ids))
        .filter_by(user_id=current_user.id, status=Suggestion.SHOWN)
        .order_by(Suggestion.id)
    ).scalars().all()
    if not suggestions:
        session.pop(RELATED_SESSION_KEY, None)
    return suggestions


@bp.route("/todos/estimate")
@login_required
def estimate_work_item():
    """入力中のタイトルから業務を推定して返す（登録フォームの JavaScript が使う）。"""
    title = (request.args.get("title") or "")[:200]
    guess = estimate(title)
    if guess is None:
        return jsonify(work_item_id=None, name=None)
    return jsonify(work_item_id=guess.work_item.id, name=guess.work_item.name)


@bp.route("/todos", methods=["POST"])
@login_required
def create():
    form = TodoForm()
    if form.validate_on_submit():
        work_item_id, changed = resolve_work_item_for_new(form.work_item.data, form.title.data)
        todo = Todo(
            user_id=current_user.id,
            title=form.title.data,
            due_date=form.due_date.data,
            work_item_id=work_item_id,
            work_item_confirmed=changed,
        )
        db.session.add(todo)
        db.session.flush()
        # 関連タスクを選んで記録し、一覧画面に表示する
        related = record_related_tasks(current_user.id, todo.work_item)
        db.session.commit()
        session[RELATED_SESSION_KEY] = [s.id for s in related]
        work_name = todo.work_item.name if todo.work_item else "その他"
        flash(f"「{todo.title}」を登録しました（業務：{work_name}）。", "success")
    else:
        for errors in form.errors.values():
            for error in errors:
                flash(error, "error")
    return redirect(url_for("todos.index"))


@bp.route("/todos/<int:todo_id>/edit", methods=["GET", "POST"])
@login_required
def edit(todo_id):
    todo = get_own_todo(todo_id)
    form = TodoForm(obj=todo)
    if form.validate_on_submit():
        todo.title = form.title.data
        todo.due_date = form.due_date.data
        value = request.form.get("work_item")
        if value is not None:  # 選択欄が送られてきたときだけ業務を変える
            if value == OTHER:
                new_id = None
            else:
                item = _selected_item(value, allowed_ids={todo.work_item_id})
                new_id = item.id if item else todo.work_item_id
            if new_id != todo.work_item_id:
                todo.work_item_id = new_id
                todo.work_item_confirmed = True
        db.session.commit()
        flash("TODOを更新しました。", "success")
        return redirect(url_for("todos.index"))
    selected = str(todo.work_item_id) if todo.work_item_id else OTHER
    return render_template(
        "todos/edit.html",
        form=form,
        todo=todo,
        work_item_groups=work_item_groups(current_item=todo.work_item),
        selected=selected,
    )


@bp.route("/todos/<int:todo_id>/toggle", methods=["POST"])
@login_required
def toggle(todo_id):
    todo = get_own_todo(todo_id)
    if todo.is_done:
        todo.mark_undone()
    else:
        todo.mark_done()
    db.session.commit()
    # 押した画面（TODO一覧や週の表示）に戻る。アプリの外へは戻さない
    return redirect(_safe_next_url(request.form.get("next")))


# ---------------------------------------------------------------------------
# 週のタスク（カレンダー表示）
# ---------------------------------------------------------------------------

WEEKDAYS = "月火水木金土日"


def _local_date(utc_dt):
    """保存している UTC の日時を、アプリのタイムゾーンの日付にする。"""
    tz = ZoneInfo(current_app.config["APP_TIMEZONE"])
    return utc_dt.replace(tzinfo=timezone.utc).astimezone(tz).date()


def _utc_start_of(day):
    """アプリのタイムゾーンでの day の 0:00 を、UTC（タイムゾーンなし）にする。"""
    tz = ZoneInfo(current_app.config["APP_TIMEZONE"])
    return datetime.combine(day, time.min, tz).astimezone(timezone.utc).replace(tzinfo=None)


def week_start_of(day):
    """day を含む週の月曜日。"""
    return day - timedelta(days=day.weekday())


def week_todos(user_id, start):
    """start（月曜日）から7日分の TODO を日ごとに分けて返す。

    - 期限がある TODO は、期限の日に表示する（完了済みも含む）
    - 期限がない TODO は、完了した日に表示する（未完了のものは週の表示には出さない）
    """
    end = start + timedelta(days=7)
    with_due = db.session.execute(
        db.select(Todo).filter(Todo.user_id == user_id, Todo.due_date >= start, Todo.due_date < end)
    ).scalars().all()
    done_without_due = db.session.execute(
        db.select(Todo).filter(
            Todo.user_id == user_id, Todo.due_date.is_(None), Todo.is_done.is_(True),
            Todo.completed_at >= _utc_start_of(start), Todo.completed_at < _utc_start_of(end))
    ).scalars().all()

    days = [[] for _ in range(7)]
    for todo in with_due:
        days[(todo.due_date - start).days].append(todo)
    for todo in done_without_due:
        index = (_local_date(todo.completed_at) - start).days
        if 0 <= index < 7:
            days[index].append(todo)
    for items in days:
        items.sort(key=lambda t: (t.is_done, t.created_at))  # 未完了を上に
    return days


@bp.route("/week")
@login_required
def week():
    current = today()
    try:
        base = date.fromisoformat(request.args.get("date", ""))
    except ValueError:
        base = current
    if not 2000 <= base.year <= 2100:  # 極端な日付で前後の週が計算できなくならないように
        base = current
    start = week_start_of(base)
    days = week_todos(current_user.id, start)

    calendar = [
        {"date": start + timedelta(days=i), "weekday": WEEKDAYS[i], "todos": days[i]}
        for i in range(7)
    ]
    all_todos = [t for d in days for t in d]
    is_this_week = start == week_start_of(current)
    # 今週を表示しているときは、先週までに期限が切れた未完了の TODO も出す
    overdue = []
    if is_this_week:
        overdue = db.session.execute(
            db.select(Todo)
            .filter(Todo.user_id == current_user.id, Todo.is_done.is_(False), Todo.due_date < start)
            .order_by(Todo.due_date)
        ).scalars().all()

    return render_template(
        "todos/week.html",
        calendar=calendar,
        start=start,
        end=start + timedelta(days=6),
        prev_week=start - timedelta(days=7),
        next_week=start + timedelta(days=7),
        this_week=week_start_of(current),
        is_this_week=is_this_week,
        today=current,
        total=len(all_todos),
        done=sum(1 for t in all_todos if t.is_done),
        overdue=overdue,
    )


@bp.route("/todos/<int:todo_id>/delete", methods=["POST"])
@login_required
def delete(todo_id):
    todo = get_own_todo(todo_id)
    db.session.delete(todo)
    db.session.commit()
    flash(f"「{todo.title}」を削除しました。", "success")
    return redirect(url_for("todos.index"))
