"""テストの共通準備。テストごとに、メモリ上の空の DB を使う。"""
import pytest

from app import create_app
from app.extensions import db


@pytest.fixture
def app():
    app = create_app(
        {
            "TESTING": True,
            "SECRET_KEY": "test",
            "SQLALCHEMY_DATABASE_URI": "sqlite:///:memory:",
            "WTF_CSRF_ENABLED": False,  # テストではフォームのCSRFトークン確認を省く
        }
    )
    with app.app_context():
        db.create_all()
        yield app
        db.session.remove()
        db.drop_all()


@pytest.fixture
def work_map(app):
    """本物の業務マップ（app/data/work_map.json）を取り込んだ状態にする。"""
    from app.seed import apply_work_map, load_work_map

    apply_work_map(load_work_map())


def work_item_id(name):
    from app.models import WorkItem

    return db.session.execute(db.select(WorkItem.id).filter_by(name=name)).scalar_one()


@pytest.fixture
def client(app):
    return app.test_client()


def register(client, username="taro", display_name="山田太郎", password="password123", confirm=None):
    return client.post(
        "/register",
        data={
            "username": username,
            "display_name": display_name,
            "password": password,
            "password_confirm": confirm if confirm is not None else password,
        },
    )


def login(client, username="taro", password="password123"):
    return client.post("/login", data={"username": username, "password": password})


@pytest.fixture
def logged_in(client):
    """登録してログインした状態の client。"""
    register(client)
    login(client)
    return client
