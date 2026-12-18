"""管理者画面：業務マップの見直しと、提案の効果の確認に使う集計。

個人の TODO をのぞき見る画面にしないよう、「その他」の TODO はタイトルと件数だけを出し、
誰が登録したかは表示しない。
"""
import secrets
from functools import wraps

from flask import Blueprint, abort, flash, make_response, redirect, render_template, url_for
from flask_login import current_user, login_required

from .extensions import db
from .models import AdminAction, Suggestion, Todo, User
from .predictor.estimator import normalize

bp = Blueprint("admin", __name__, url_prefix="/admin")

OTHER_TITLES_LIMIT = 100
ACTIONS_LIMIT = 20

# 仮パスワードに使う文字（読み間違えやすい 0/O、1/l/I は使わない）
TEMP_PASSWORD_CHARS = "abcdefghjkmnpqrstuvwxyzABCDEFGHJKLMNPQRSTUVWXYZ23456789"


def generate_temp_password():
    """伝えやすいよう4文字ずつ区切った、12文字の仮パスワード（例：Kp7x-Qm3a-Z9wd）。"""
    chars = "".join(secrets.choice(TEMP_PASSWORD_CHARS) for _ in range(12))
    return "-".join(chars[i:i + 4] for i in range(0, 12, 4))

KIND_LABELS = {
    Suggestion.KIND_WORK_IDEA: "仕事の提案（できる仕事を増やす）",
    Suggestion.KIND_RELATED_TASK: "関連タスク（TODO登録時）",
}


def admin_required(view):
    @wraps(view)
    @login_required
    def wrapped(*args, **kwargs):
        if not current_user.is_admin:
            abort(403)
        return view(*args, **kwargs)

    return wrapped


def _rate(part, total):
    return round(part * 100 / total) if total else None


def overview():
    users = db.session.execute(db.select(db.func.count(User.id))).scalar()
    todos = db.session.execute(db.select(db.func.count(Todo.id))).scalar()
    other = db.session.execute(
        db.select(db.func.count(Todo.id)).filter(Todo.work_item_id.is_(None))
    ).scalar()
    corrected = db.session.execute(
        db.select(db.func.count(Todo.id)).filter(Todo.work_item_confirmed.is_(True))
    ).scalar()
    return {
        "users": users,
        "todos": todos,
        "other": other,
        "other_rate": _rate(other, todos),
        "corrected": corrected,
        "corrected_rate": _rate(corrected, todos),
    }


def other_titles(limit=OTHER_TITLES_LIMIT):
    """業務が「その他」の TODO を、同じタイトルごとにまとめる（件数の多い順）。"""
    rows = db.session.execute(
        db.select(Todo.title, Todo.user_id, Todo.created_at)
        .filter(Todo.work_item_id.is_(None))
        .order_by(Todo.created_at.desc())
    ).all()
    groups = {}
    for title, user_id, created_at in rows:
        key = normalize(title).strip()
        g = groups.setdefault(key, {"title": title, "count": 0, "users": set(), "latest": created_at})
        g["count"] += 1
        g["users"].add(user_id)
    result = [
        {"title": g["title"], "count": g["count"], "users": len(g["users"]), "latest": g["latest"]}
        for g in groups.values()
    ]
    result.sort(key=lambda g: (-g["count"], -g["latest"].timestamp()))
    return result[:limit], len(result)


def suggestion_stats():
    """提案の種類（仕組み）ごとの反応。"""
    rows = db.session.execute(
        db.select(Suggestion.kind, Suggestion.mechanism, Suggestion.status, db.func.count())
        .group_by(Suggestion.kind, Suggestion.mechanism, Suggestion.status)
    ).all()
    table = {}
    for kind, mechanism, status, count in rows:
        row = table.setdefault((kind, mechanism), {
            "kind": KIND_LABELS.get(kind, kind), "mechanism": mechanism,
            "total": 0, Suggestion.ADDED: 0, Suggestion.DISMISSED: 0, Suggestion.SHOWN: 0,
        })
        row[status] = row.get(status, 0) + count
        row["total"] += count
    result = []
    for row in table.values():
        row["added_rate"] = _rate(row[Suggestion.ADDED], row["total"])
        row["dismissed_rate"] = _rate(row[Suggestion.DISMISSED], row["total"])
        result.append(row)
    kind_order = list(KIND_LABELS.values())
    result.sort(key=lambda r: (kind_order.index(r["kind"]) if r["kind"] in kind_order else 99,
                               -r["total"]))
    return result


def user_rows():
    counts = dict(db.session.execute(
        db.select(Todo.user_id, db.func.count()).group_by(Todo.user_id)
    ).all())
    users = db.session.execute(db.select(User).order_by(User.created_at)).scalars()
    return [{"user": u, "todos": counts.get(u.id, 0)} for u in users]


def recent_actions(limit=ACTIONS_LIMIT):
    return db.session.execute(
        db.select(AdminAction).order_by(AdminAction.created_at.desc(), AdminAction.id.desc()).limit(limit)
    ).scalars().all()


@bp.route("/")
@admin_required
def index():
    titles, title_kinds = other_titles()
    return render_template(
        "admin/index.html",
        overview=overview(),
        other_titles=titles,
        other_title_kinds=title_kinds,
        stats=suggestion_stats(),
        users=user_rows(),
        actions=recent_actions(),
    )


@bp.route("/users/<int:user_id>/reset-password", methods=["POST"])
@admin_required
def reset_password(user_id):
    """仮パスワードを発行する。本人は次のログインで新しいパスワードを決める。"""
    target = db.session.get(User, user_id)
    if target is None:
        abort(404)
    if target.id == current_user.id:
        flash("自分のパスワードは、プロフィール画面で変更してください。", "error")
        return redirect(url_for("admin.index"))

    temp_password = generate_temp_password()
    target.set_password(temp_password)
    target.must_change_password = True
    target.unlock()  # ロック中でも、仮パスワードですぐにログインできるようにする
    db.session.add(AdminAction(admin_id=current_user.id, target_user_id=target.id,
                               action=AdminAction.RESET_PASSWORD))
    db.session.commit()

    # 仮パスワードはこの画面に1回だけ表示する。
    # （リダイレクト先で出すとセッションのクッキーに入ってしまうので、ここで直接表示する）
    response = make_response(render_template("admin/temp_password.html", target=target,
                                              temp_password=temp_password))
    response.headers["Cache-Control"] = "no-store"
    return response
