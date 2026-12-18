"""プロフィール：表示名、興味のある分野、経験の公開設定、パスワードの変更。

管理者が仮パスワードを発行したユーザーは、新しいパスワードを決めるまで
「パスワードを決める」画面（とログアウト）しか使えない。
"""
from flask import Blueprint, current_app, flash, redirect, render_template, request, url_for
from flask_login import current_user, login_required

from .extensions import db
from .forms import PasswordChangeForm, ProfileForm
from .models import Field, UserInterest

bp = Blueprint("profile", __name__)

# 仮パスワードのままでも開ける画面
ALLOWED_WHILE_TEMP_PASSWORD = {
    "profile.set_password", "profile.change_password", "auth.logout", "static", "main.health",
}


@bp.before_app_request
def require_new_password():
    if (current_user.is_authenticated and current_user.must_change_password
            and request.endpoint not in ALLOWED_WHILE_TEMP_PASSWORD):
        return redirect(url_for("profile.set_password"))
    return None


def field_choices():
    fields = db.session.execute(
        db.select(Field).filter_by(is_active=True).order_by(Field.sort_order)
    ).scalars()
    return [(f.id, f.name) for f in fields]


def interest_ids(user_id):
    return set(db.session.execute(
        db.select(UserInterest.field_id).filter_by(user_id=user_id)
    ).scalars())


def _render(profile_form=None, password_form=None):
    if profile_form is None:
        profile_form = ProfileForm(
            display_name=current_user.display_name,
            interests=sorted(interest_ids(current_user.id)),
            share_experience=current_user.share_experience,
        )
        profile_form.interests.choices = field_choices()
    return render_template(
        "profile/index.html",
        profile_form=profile_form,
        password_form=password_form or PasswordChangeForm(),
    )


@bp.route("/profile")
@login_required
def index():
    return _render()


@bp.route("/profile", methods=["POST"])
@login_required
def update():
    form = ProfileForm()
    form.interests.choices = field_choices()  # この中にない値は入力チェックで弾かれる
    if not form.validate_on_submit():
        return _render(profile_form=form), 400

    current_user.display_name = form.display_name.data
    current_user.share_experience = form.share_experience.data
    chosen = set(form.interests.data or [])
    db.session.execute(db.delete(UserInterest).filter_by(user_id=current_user.id))
    for field_id in chosen:
        db.session.add(UserInterest(user_id=current_user.id, field_id=field_id))
    db.session.commit()
    flash("プロフィールを保存しました。", "success")
    return redirect(url_for("profile.index"))


def _render_set_password(form=None):
    form = form or PasswordChangeForm()
    form.current_password.label.text = "仮パスワード"
    form.submit.label.text = "このパスワードにする"
    return render_template("profile/set_password.html", password_form=form)


@bp.route("/profile/set-password")
@login_required
def set_password():
    """仮パスワードでログインした人が、新しいパスワードを決める画面。"""
    if not current_user.must_change_password:
        return redirect(url_for("profile.index"))
    return _render_set_password()


@bp.route("/profile/password", methods=["POST"])
@login_required
def change_password():
    user = current_user._get_current_object()
    forced = user.must_change_password
    render_error = _render_set_password if forced else (lambda form: _render(password_form=form))

    form = PasswordChangeForm()
    if not form.validate_on_submit():
        return render_error(form), 400

    if user.is_locked():
        flash("パスワードの確認に続けて失敗したため、一時的にロックしています。しばらくしてからお試しください。", "error")
        return redirect(url_for("profile.set_password" if forced else "profile.index"))
    if not user.check_password(form.current_password.data):
        # ログインと同じく、失敗が続いたらロックする（今のパスワードの総当たりを防ぐ）
        user.record_login_failure(
            current_app.config["LOGIN_MAX_FAILURES"], current_app.config["LOGIN_LOCK_MINUTES"]
        )
        db.session.commit()
        form.current_password.errors.append(
            "仮パスワードが違います。" if forced else "今のパスワードが違います。")
        return render_error(form), 400
    if form.new_password.data == form.current_password.data:
        form.new_password.errors.append("今と同じパスワードは使えません。")
        return render_error(form), 400

    user.set_password(form.new_password.data)
    user.must_change_password = False
    user.record_login_success()
    db.session.commit()
    flash("パスワードを変更しました。", "success")
    return redirect(url_for("todos.index" if forced else "profile.index"))
