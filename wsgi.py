"""gunicorn から読み込まれる入口のファイル。"""
from app import create_app

app = create_app()
