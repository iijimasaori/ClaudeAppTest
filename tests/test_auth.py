"""ユーザー登録・ログイン・ログアウトのテスト。"""
from app.extensions import db
from app.models import User

from .conftest import login, register


def get_user(username):
    return db.session.execute(db.select(User).filter_by(username=username)).scalar_one_or_none()


def test_トップページはログインが必要(client):
    res = client.get("/")
    assert res.status_code == 302
    assert "/login" in res.headers["Location"]


def test_ヘルスチェックはログイン不要(client):
    res = client.get("/health")
    assert res.status_code == 200
    assert res.get_json() == {"status": "ok"}


def test_登録してログインできる(client):
    res = register(client)
    assert res.status_code == 302
    assert "/login" in res.headers["Location"]

    res = login(client)
    assert res.status_code == 302

    res = client.get("/")
    assert res.status_code == 200
    html = res.get_data(as_text=True)
    assert "山田太郎" in html
    assert "TODOを登録" in html


def test_パスワードはハッシュ化して保存される(client):
    register(client)
    user = get_user("taro")
    assert user.password_hash != "password123"
    assert user.check_password("password123")


def test_最初の登録者だけが管理者になる(client):
    register(client, username="first")
    register(client, username="second")
    assert get_user("first").is_admin is True
    assert get_user("second").is_admin is False


def test_同じユーザー名では登録できない(client):
    register(client)
    res = register(client, display_name="別の人")
    assert res.status_code == 200
    assert "すでに使われています" in res.get_data(as_text=True)


def test_パスワードが短いと登録できない(client):
    res = register(client, password="short")
    assert res.status_code == 200
    assert get_user("taro") is None


def test_確認用パスワードが違うと登録できない(client):
    res = register(client, confirm="different123")
    assert res.status_code == 200
    assert get_user("taro") is None


def test_パスワードが違うとログインできない(client):
    register(client)
    res = login(client, password="wrong-password")
    assert res.status_code == 200
    assert "ユーザー名またはパスワードが違います" in res.get_data(as_text=True)
    assert client.get("/").status_code == 302


def test_存在しないユーザーでも同じメッセージになる(client):
    res = login(client, username="nobody")
    assert "ユーザー名またはパスワードが違います" in res.get_data(as_text=True)


def test_5回続けて失敗するとロックされる(client):
    register(client)
    for _ in range(5):
        login(client, password="wrong-password")

    # ロック中は正しいパスワードでもログインできない
    res = login(client)
    assert res.status_code == 200
    assert "ロック" in res.get_data(as_text=True)
    assert get_user("taro").is_locked()


def test_ログインに成功すると失敗回数がリセットされる(client):
    register(client)
    for _ in range(4):
        login(client, password="wrong-password")
    login(client)
    assert get_user("taro").failed_login_count == 0


def test_ログアウトできる(client):
    register(client)
    login(client)
    res = client.post("/logout")
    assert res.status_code == 302
    assert client.get("/").status_code == 302


def test_外部サイトへのリダイレクトはしない(client):
    register(client)
    res = client.post(
        "/login?next=//evil.example.com",
        data={"username": "taro", "password": "password123"},
    )
    assert res.headers["Location"] == "/"
