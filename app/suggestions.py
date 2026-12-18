"""提案への反応（［＋追加］［やってみる］／［不要］［興味なし］）。"""
from flask import Blueprint, abort, flash, redirect, url_for
from flask_login import current_user, login_required

from .extensions import db
from .models import Suggestion, Todo

bp = Blueprint("suggestions", __name__, url_prefix="/suggestions")


def get_own_suggestion(suggestion_id):
    s = db.session.get(Suggestion, suggestion_id)
    if s is None or s.user_id != current_user.id:
        abort(404)
    return s


def back_to(s):
    """提案を表示していた画面に戻る。"""
    if s.kind == Suggestion.KIND_WORK_IDEA:
        return redirect(url_for("skills.index"))
    return redirect(url_for("todos.index"))


@bp.route("/<int:suggestion_id>/add", methods=["POST"])
@login_required
def add(suggestion_id):
    s = get_own_suggestion(suggestion_id)
    if s.status != Suggestion.SHOWN:
        flash("この提案にはすでに回答しています。", "error")
        return back_to(s)
    db.session.add(Todo(
        user_id=current_user.id,
        title=s.title,
        work_item_id=s.work_item_id,
        suggestion_id=s.id,
    ))
    s.respond(Suggestion.ADDED)
    db.session.commit()
    flash(f"「{s.title}」をTODOに追加しました。", "success")
    return back_to(s)


@bp.route("/<int:suggestion_id>/dismiss", methods=["POST"])
@login_required
def dismiss(suggestion_id):
    s = get_own_suggestion(suggestion_id)
    if s.status == Suggestion.SHOWN:
        s.respond(Suggestion.DISMISSED)
        db.session.commit()
    return back_to(s)
