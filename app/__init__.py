import os
from datetime import timedelta

import click
from flask import Flask

from .extensions import csrf, db, login_manager


# あとから足した列（すでにある DB には create_all では足されないので、起動時に足す）。
# （表, 列, 列の定義）。データは消さずに列だけ足す。足せるのは「既定値つき」の列に限る
ADDED_COLUMNS = (
    ("users", "must_change_password", "BOOLEAN NOT NULL DEFAULT 0"),
)


def add_missing_columns():
    """ADDED_COLUMNS のうち、DB にまだない列を足す。足した (表, 列) のリストを返す。"""
    from sqlalchemy import inspect, text

    inspector = inspect(db.engine)
    added = []
    for table, column, ddl in ADDED_COLUMNS:
        if not inspector.has_table(table):
            continue
        existing = {c["name"] for c in inspector.get_columns(table)}
        if column not in existing:
            with db.engine.begin() as conn:
                conn.execute(text(f"ALTER TABLE {table} ADD COLUMN {column} {ddl}"))
            added.append((table, column))
    return added


def create_app(test_config=None):
    """アプリを作って返す（Flask の「アプリケーションファクトリ」という書き方）。"""
    app = Flask(__name__)

    # 設定は環境変数（.env）から読み込む。秘密鍵はコードに直接書かない。
    app.config.from_mapping(
        SECRET_KEY=os.environ.get("SECRET_KEY", "dev-only-change-me"),
        SQLALCHEMY_DATABASE_URI=os.environ.get("DATABASE_URL", "sqlite:////app/data/todo.db"),
        # セッション（ログイン状態）の設定
        PERMANENT_SESSION_LIFETIME=timedelta(hours=8),
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
        SESSION_COOKIE_SECURE=os.environ.get("SESSION_COOKIE_SECURE", "false").lower() == "true",
        # ログイン失敗が続いたときのロック
        LOGIN_MAX_FAILURES=5,
        LOGIN_LOCK_MINUTES=15,
        # 日付の表示や「今日」の判定に使うタイムゾーン
        APP_TIMEZONE=os.environ.get("APP_TIMEZONE", "Asia/Tokyo"),
        # スキルマップの経験レベル：（この回数以上, 表示）。多い順に書く
        SKILL_LEVELS=((10, "得意"), (5, "慣れている"), (1, "経験あり")),
        # 仕事の提案の点数配分などを変えるときに書く（初期値は app/predictor/work_ideas.py の DEFAULT_SETTINGS）
        # 例：{"max_ideas": 7, "interest_bonus": 4}
        WORK_IDEA_SETTINGS={},
    )
    if test_config:
        app.config.update(test_config)

    db.init_app(app)
    csrf.init_app(app)
    login_manager.init_app(app)
    login_manager.login_view = "auth.login"
    login_manager.login_message = "ログインしてください。"
    login_manager.login_message_category = "error"

    from . import models  # noqa: F401  テーブル定義を読み込む
    from .admin import bp as admin_bp
    from .auth import bp as auth_bp
    from .main import bp as main_bp
    from .profile import bp as profile_bp
    from .skills import bp as skills_bp
    from .suggestions import bp as suggestions_bp
    from .todos import bp as todos_bp

    app.register_blueprint(auth_bp)
    app.register_blueprint(main_bp)
    app.register_blueprint(todos_bp)
    app.register_blueprint(suggestions_bp)
    app.register_blueprint(skills_bp)
    app.register_blueprint(profile_bp)
    app.register_blueprint(admin_bp)

    @app.cli.command("init-db")
    def init_db():
        """テーブルがなければ作る（すでにあるテーブルとデータはそのまま）。"""
        db.create_all()
        for table, column in add_missing_columns():
            click.echo(f"列を追加しました：{table}.{column}")
        click.echo("DB を準備しました。")

    from .seed import register_commands

    register_commands(app)  # flask seed / flask work-map-sheet

    return app
