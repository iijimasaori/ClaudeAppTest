"""ユーザー登録・ログイン・ログアウト。"""
from flask import Blueprint, current_app, flash, redirect, render_template, request, session, url_for
from flask_login import current_user, login_required, login_user, logout_user
from werkzeug.security import check_password_hash, generate_password_hash

from .extensions import db
from .forms import LoginForm, RegisterForm
from .models import User

bp = Blueprint("auth", __name__)

# 存在しないユーザー名でも、パスワード確認と同じくらい時間をかけるためのダミー。
# （応答時間の差から「そのユーザー名が存在するか」を推測されないようにする）
_DUMMY_HASH = generate_password_hash("dummy-password")


def _safe_next_url(target):
    """移動先が、このアプリの中のページかどうかを確認する（外部サイトへ飛ばされないように）。"""
    # 「//example.com」や「/\example.com」はブラウザが外部サイトとして扱うので認めない
    if target and target.startswith("/") and not target.startswith("//") and "\\" not in target:
        return target
    return url_for("todos.index")


@bp.route("/register", methods=["GET", "POST"])
def register():
    if current_user.is_authenticated:
        return redirect(url_for("todos.index"))

    form = RegisterForm()
    if form.validate_on_submit():
        user = User(username=form.username.data, display_name=form.display_name.data)
        user.set_password(form.password.data)
        # 最初に登録した人を管理者にする
        user.is_admin = db.session.execute(db.select(db.func.count(User.id))).scalar() == 0
        db.session.add(user)
        db.session.commit()
        flash("登録しました。ログインしてください。", "success")
        return redirect(url_for("auth.login"))
    return render_template("auth/register.html", form=form)


@bp.route("/login", methods=["GET", "POST"])
def login():
    if current_user.is_authenticated:
        return redirect(url_for("todos.index"))

    form = LoginForm()
    if form.validate_on_submit():
        user = db.session.execute(
            db.select(User).filter_by(username=form.username.data)
        ).scalar_one_or_none()

        if user is None:
            check_password_hash(_DUMMY_HASH, form.password.data)
            flash("ユーザー名またはパスワードが違います。", "error")
        elif user.is_locked():
            flash("ログインに続けて失敗したため、一時的にロックしています。しばらくしてからお試しください。", "error")
        elif not user.check_password(form.password.data):
            user.record_login_failure(
                current_app.config["LOGIN_MAX_FAILURES"],
                current_app.config["LOGIN_LOCK_MINUTES"],
            )
            db.session.commit()
            flash("ユーザー名またはパスワードが違います。", "error")
        else:
            user.record_login_success()
            db.session.commit()
            session.clear()  # ログイン前のセッションを引き継がない
            login_user(user)
            session.permanent = True  # 設定した有効期限でセッションを切る
            return redirect(_safe_next_url(request.args.get("next")))

    return render_template("auth/login.html", form=form)


@bp.route("/logout", methods=["POST"])
@login_required
def logout():
    logout_user()
    session.clear()
    flash("ログアウトしました。", "success")
    return redirect(url_for("auth.login"))
