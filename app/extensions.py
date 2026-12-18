"""アプリ全体で使う拡張機能をまとめて作っておく場所。

ここで作ったものを、create_app() の中でアプリに結びつける。
"""
from flask_login import LoginManager
from flask_sqlalchemy import SQLAlchemy
from flask_wtf import CSRFProtect

db = SQLAlchemy()
login_manager = LoginManager()
csrf = CSRFProtect()
