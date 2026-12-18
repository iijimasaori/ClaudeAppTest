"""管理者による仮パスワードの発行と、次のログインでのパスワード変更のテスト。"""
import re
from datetime import timedelta

from sqlalchemy import inspect, text

from app import add_missing_columns
from app.admin import TEMP_PASSWORD_CHARS, generate_temp_password
from app.extensions import db
from app.models import AdminAction, User, utcnow
from tests.conftest import login, register


def user(username):
    return db.session.execute(db.select(User).filter_by(username=username)).scalar_one()


def setup_users(client):
    register(client, username="admin", display_name="管理者さん")  # 最初の登録者が管理者
    register(client)  # taro（一般）


def issue_temp_password(client, target="taro"):
    """管理者としてログインし、仮パスワードを発行して、その値を返す。"""
    login(client, username="admin")
    response = client.post(f"/admin/users/{user(target).id}/reset-password")
    assert response.status_code == 200
    assert response.headers["Cache-Control"] == "no-store"
    html = response.get_data(as_text=True)
    temp = re.search(r"<code>([^<]+)</code>", html).group(1)
    client.post("/logout")
    return temp


def test_temp_password_format():
    for _ in range(50):
        p = generate_temp_password()
        assert re.fullmatch(r"[^-]{4}-[^-]{4}-[^-]{4}", p)
        assert all(c in TEMP_PASSWORD_CHARS for c in p.replace("-", ""))
    assert len({generate_temp_password() for _ in range(50)}) == 50


def test_only_admin_can_reset(client):
    setup_users(client)
    login(client)  # taro
    response = client.post(f"/admin/users/{user('admin').id}/reset-password")
    assert response.status_code == 403
    assert user("admin").check_password("password123")


def test_admin_cannot_reset_self(client):
    setup_users(client)
    login(client, username="admin")
    response = client.post(f"/admin/users/{user('admin').id}/reset-password", follow_redirects=True)
    assert "自分のパスワードは、プロフィール画面で変更してください。" in response.get_data(as_text=True)
    assert user("admin").check_password("password123")
    assert not user("admin").must_change_password


def test_reset_unknown_user_is_404(client):
    setup_users(client)
    login(client, username="admin")
    assert client.post("/admin/users/9999/reset-password").status_code == 404


def test_reset_requires_post(client):
    setup_users(client)
    login(client, username="admin")
    assert client.get(f"/admin/users/{user('taro').id}/reset-password").status_code == 405


def test_full_flow(client):
    setup_users(client)
    temp = issue_temp_password(client)

    taro = user("taro")
    assert taro.must_change_password
    assert taro.check_password(temp)
    assert not taro.check_password("password123")  # 古いパスワードは使えない

    # 記録が残る（仮パスワードそのものは記録しない）
    action = db.session.execute(db.select(AdminAction)).scalar_one()
    assert (action.admin.username, action.target_user.username, action.label) == ("admin", "taro", "仮パスワードを発行")

    # 仮パスワードでログインすると、ほかの画面は「新しいパスワードを決める」画面に飛ばされる
    assert login(client, password=temp).status_code == 302
    for path in ("/", "/week", "/skills", "/profile", "/todos/estimate?title=a"):
        response = client.get(path)
        assert response.status_code == 302, path
        assert response.headers["Location"].endswith("/profile/set-password"), path
    response = client.post("/todos", data={"title": "勝手に登録"})
    assert response.headers["Location"].endswith("/profile/set-password")

    html = client.get("/profile/set-password").get_data(as_text=True)
    assert "新しいパスワードを決めてください" in html
    assert "仮パスワード" in html
    assert 'href="/week"' not in html  # メニューは出さない

    # 仮パスワードと同じものにはできない
    response = client.post("/profile/password", data={
        "current_password": temp, "new_password": temp, "new_password_confirm": temp})
    assert response.status_code == 400
    assert "今と同じパスワードは使えません。" in response.get_data(as_text=True)

    # 仮パスワードを間違えた
    response = client.post("/profile/password", data={
        "current_password": "wrong", "new_password": "mynewpass789", "new_password_confirm": "mynewpass789"})
    assert response.status_code == 400
    assert "仮パスワードが違います。" in response.get_data(as_text=True)

    # 新しいパスワードを決めると、ふつうに使える
    response = client.post("/profile/password", data={
        "current_password": temp, "new_password": "mynewpass789", "new_password_confirm": "mynewpass789"})
    assert response.headers["Location"].endswith("/")
    db.session.expire_all()
    assert not user("taro").must_change_password
    assert client.get("/").status_code == 200

    client.post("/logout")
    assert login(client, password=temp).status_code == 200  # 仮パスワードはもう使えない
    assert login(client, password="mynewpass789").status_code == 302


def test_logout_is_allowed_with_temp_password(client):
    setup_users(client)
    temp = issue_temp_password(client)
    login(client, password=temp)
    response = client.post("/logout")
    assert response.headers["Location"].endswith("/login")


def test_reset_unlocks_locked_user(client):
    setup_users(client)
    taro = user("taro")
    taro.locked_until = utcnow() + timedelta(minutes=15)
    db.session.commit()
    temp = issue_temp_password(client)
    assert not user("taro").is_locked()
    assert login(client, password=temp).status_code == 302


def test_admin_page_shows_status_and_log(client):
    setup_users(client)
    issue_temp_password(client)
    login(client, username="admin")
    html = client.get("/admin/").get_data(as_text=True)
    assert "仮パスワード（未変更）" in html
    assert "管理者の操作の記録" in html
    assert "山田太郎（taro）" in html
    # 自分の行には発行ボタンを出さない（ボタンは taro の分の1つだけ）
    assert html.count("/reset-password") == 1


def test_add_missing_columns_keeps_data(app):
    db.session.add(User(username="old", display_name="既存", password_hash="x"))
    db.session.commit()
    with db.engine.begin() as conn:
        conn.execute(text("ALTER TABLE users DROP COLUMN must_change_password"))
    assert "must_change_password" not in {c["name"] for c in inspect(db.engine).get_columns("users")}

    assert add_missing_columns() == [("users", "must_change_password")]
    assert add_missing_columns() == []  # 2回目は何もしない
    db.session.expire_all()
    old = user("old")
    assert old.display_name == "既存"
    assert old.must_change_password is False
