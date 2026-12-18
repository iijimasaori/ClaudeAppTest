"""プロフィール（表示名・興味のある分野・経験の公開・パスワード変更）のテスト。"""
from app.extensions import db
from app.models import Field, User, UserInterest
from app.predictor.work_ideas import generate_ideas
from tests.conftest import login, register


def taro():
    return db.session.execute(db.select(User).filter_by(username="taro")).scalar_one()


def field_id(name):
    return db.session.execute(db.select(Field.id).filter_by(name=name)).scalar_one()


def interests_of(user):
    return set(db.session.execute(
        db.select(Field.name).join(UserInterest, UserInterest.field_id == Field.id)
        .filter(UserInterest.user_id == user.id)
    ).scalars())


def test_requires_login(client):
    assert client.get("/profile").status_code == 302


def test_page_shows_current_settings(logged_in, work_map):
    db.session.add(UserInterest(user_id=taro().id, field_id=field_id("経理")))
    db.session.commit()
    html = logged_in.get("/profile").get_data(as_text=True)
    assert "プロフィール" in html
    assert 'value="山田太郎"' in html
    assert "カスタマーサポート" in html  # 分野の選択肢
    keiri = field_id("経理")
    checked = [line for line in html.splitlines() if "checked" in line and 'name="interests"' in line]
    assert len(checked) == 1 and f'value="{keiri}"' in checked[0]
    assert 'href="/profile"' in html  # ヘッダーの名前からプロフィールへ


def test_update_profile(logged_in, work_map):
    response = logged_in.post("/profile", data={
        "display_name": "  山田 太郎（経理）  ",
        "interests": [field_id("経理"), field_id("営業")],
        "share_experience": "y",
    })
    assert response.status_code == 302
    user = taro()
    assert user.display_name == "山田 太郎（経理）"
    assert user.share_experience is True
    assert interests_of(user) == {"経理", "営業"}

    # 選び直すと入れ替わる。チェックを外すと公開をやめる
    logged_in.post("/profile", data={"display_name": "山田太郎", "interests": [field_id("法務・コンプライアンス")]})
    db.session.expire_all()
    user = taro()
    assert interests_of(user) == {"法務・コンプライアンス"}
    assert user.share_experience is False

    logged_in.post("/profile", data={"display_name": "山田太郎"})
    db.session.expire_all()
    assert interests_of(taro()) == set()


def test_invalid_field_id_is_rejected(logged_in, work_map):
    response = logged_in.post("/profile", data={"display_name": "山田太郎", "interests": [99999]})
    assert response.status_code == 400
    assert interests_of(taro()) == set()


def test_display_name_is_required(logged_in, work_map):
    response = logged_in.post("/profile", data={"display_name": "   "})
    assert response.status_code == 400
    assert "表示名を入力してください。" in response.get_data(as_text=True)
    assert taro().display_name == "山田太郎"


def test_interests_change_work_ideas(logged_in, work_map):
    logged_in.post("/profile", data={"display_name": "山田太郎", "interests": [field_id("法務・コンプライアンス")]})
    ideas = generate_ideas(taro())
    assert len(ideas) == 5
    # 興味のある分野の業務が先頭に来る（足りない分はほかの分野から補う）
    assert ideas[0].work_item.field.name == "法務・コンプライアンス"
    assert ideas[0].reason == "興味のある分野（法務・コンプライアンス）の基本業務です"


def test_change_password(client):
    register(client)
    login(client)
    response = client.post("/profile/password", data={
        "current_password": "password123",
        "new_password": "newpassword456",
        "new_password_confirm": "newpassword456",
    })
    assert response.status_code == 302
    client.post("/logout")
    assert login(client, password="password123").status_code == 200  # 古いパスワードでは入れない
    assert login(client, password="newpassword456").status_code == 302


def test_change_password_wrong_current(logged_in):
    response = logged_in.post("/profile/password", data={
        "current_password": "wrong-password",
        "new_password": "newpassword456",
        "new_password_confirm": "newpassword456",
    })
    assert response.status_code == 400
    assert "今のパスワードが違います。" in response.get_data(as_text=True)
    assert taro().check_password("password123")


def test_change_password_locks_after_repeated_failures(logged_in):
    for _ in range(5):
        logged_in.post("/profile/password", data={
            "current_password": "wrong-password",
            "new_password": "newpassword456",
            "new_password_confirm": "newpassword456",
        })
    response = logged_in.post("/profile/password", data={
        "current_password": "password123",
        "new_password": "newpassword456",
        "new_password_confirm": "newpassword456",
    }, follow_redirects=True)
    assert "一時的にロックしています" in response.get_data(as_text=True)
    assert taro().check_password("password123")


def test_change_password_validation(logged_in):
    response = logged_in.post("/profile/password", data={
        "current_password": "password123",
        "new_password": "short",
        "new_password_confirm": "short",
    })
    assert response.status_code == 400
    assert "8文字以上" in response.get_data(as_text=True)

    response = logged_in.post("/profile/password", data={
        "current_password": "password123",
        "new_password": "newpassword456",
        "new_password_confirm": "different456",
    })
    assert response.status_code == 400
    assert "パスワードが一致しません。" in response.get_data(as_text=True)


def test_display_name_is_escaped(logged_in):
    logged_in.post("/profile", data={"display_name": "<b>太郎</b>"})
    html = logged_in.get("/profile").get_data(as_text=True)
    assert "<b>太郎</b>" not in html
    assert "&lt;b&gt;太郎&lt;/b&gt;" in html
