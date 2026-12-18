"""アプリ全体に関わるページ。"""
from flask import Blueprint

bp = Blueprint("main", __name__)


@bp.route("/health")
def health():
    # 動作確認用。Docker のヘルスチェックでも使う（ログイン不要）。
    return {"status": "ok"}
