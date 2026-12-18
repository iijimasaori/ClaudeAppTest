"""管理者画面のテスト。"""
from app.admin import other_titles, overview, suggestion_stats
from app.extensions import db
from app.models import Suggestion, Todo, User
from tests.conftest import login, register, work_item_id


def user(username):
    return db.session.execute(db.select(User).filter_by(username=username)).scalar_one()


def setup_two_users(client):
    """最初に登録した admin（管理者）と、一般ユーザーの taro を作る。"""
    register(client, username="admin", display_name="管理者さん")
    register(client)  # taro


def test_requires_login(client):
    assert client.get("/admin/").status_code == 302


def test_normal_user_gets_403(client):
    setup_two_users(client)
    login(client)  # taro
    assert client.get("/admin/").status_code == 403
    assert 'href="/admin/"' not in client.get("/").get_data(as_text=True)


def test_admin_can_open(client):
    setup_two_users(client)
    login(client, username="admin")
    html = client.get("/admin/").get_data(as_text=True)
    assert "管理" in html
    assert 'href="/admin/"' in client.get("/").get_data(as_text=True)
    assert "管理者さん" in html and "山田太郎" in html


def test_other_titles_are_grouped_without_names(client, work_map):
    setup_two_users(client)
    admin, taro = user("admin"), user("taro")
    for u, title in ((admin, "社内報の原稿"), (taro, "社内報の原稿"), (taro, "社内報の原稿 "),
                     (taro, "花壇の水やり")):
        db.session.add(Todo(user_id=u.id, title=title))
    db.session.add(Todo(user_id=taro.id, title="請求書を作る", work_item_id=work_item_id("請求書の発行")))
    db.session.commit()

    titles, kinds = other_titles()
    assert kinds == 2
    assert (titles[0]["title"].strip(), titles[0]["count"], titles[0]["users"]) == ("社内報の原稿", 3, 2)
    assert titles[1]["title"] == "花壇の水やり"

    login(client, username="admin")
    html = client.get("/admin/").get_data(as_text=True)
    section = html[html.index("業務が「その他」になったTODO"):html.index("提案への反応")]
    assert "社内報の原稿" in section
    assert "請求書を作る" not in section  # 業務に結びついたものは出さない
    assert "山田太郎" not in section  # 誰が登録したかは出さない


def test_overview_counts(client, work_map):
    setup_two_users(client)
    taro = user("taro")
    db.session.add(Todo(user_id=taro.id, title="その他1"))
    db.session.add(Todo(user_id=taro.id, title="請求", work_item_id=work_item_id("請求書の発行"),
                        work_item_confirmed=True))
    db.session.commit()
    ov = overview()
    assert (ov["users"], ov["todos"], ov["other"], ov["other_rate"], ov["corrected"]) == (2, 2, 1, 50, 1)


def test_suggestion_stats(client):
    setup_two_users(client)
    taro = user("taro")
    for mechanism, status in (("発展", "added"), ("発展", "dismissed"), ("発展", "shown"), ("発展", "added"),
                              ("応用", "dismissed")):
        db.session.add(Suggestion(user_id=taro.id, kind="work_idea", mechanism=mechanism,
                                  title=f"{mechanism}{status}", status=status))
    db.session.add(Suggestion(user_id=taro.id, kind="related_task", mechanism="準備", title="準備", status="added"))
    db.session.commit()

    stats = {(s["kind"], s["mechanism"]): s for s in suggestion_stats()}
    growth = stats[("仕事の提案（できる仕事を増やす）", "発展")]
    assert (growth["total"], growth["added"], growth["dismissed"], growth["shown"], growth["added_rate"]) == (4, 2, 1, 1, 50)
    assert stats[("仕事の提案（できる仕事を増やす）", "応用")]["added_rate"] == 0
    assert stats[("関連タスク（TODO登録時）", "準備")]["added_rate"] == 100
    # 仕事の提案が先に並ぶ
    assert suggestion_stats()[0]["kind"] == "仕事の提案（できる仕事を増やす）"

    login(client, username="admin")
    html = client.get("/admin/").get_data(as_text=True)
    assert "提案への反応" in html and "50%" in html


def test_titles_are_escaped(client):
    setup_two_users(client)
    db.session.add(Todo(user_id=user("taro").id, title="<script>alert(1)</script>"))
    db.session.commit()
    login(client, username="admin")
    html = client.get("/admin/").get_data(as_text=True)
    assert "<script>alert(1)</script>" not in html
