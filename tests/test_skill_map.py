"""ステップ7：スキルマップのテスト。"""
import pytest

from app.extensions import db
from app.models import Todo, User
from app.predictor.skill_map import build_skill_map, level_label
from tests.conftest import work_item_id


@pytest.mark.parametrize(
    "count, label",
    [(0, "未経験"), (1, "経験あり"), (4, "経験あり"), (5, "慣れている"), (9, "慣れている"), (10, "得意"), (30, "得意")],
)
def test_level_label(count, label):
    assert level_label(count) == label


def make_user(name="taro"):
    user = User(username=name, display_name=name)
    user.set_password("password123")
    db.session.add(user)
    db.session.commit()
    return user


def add_todos(user, work_name, done, open_=0):
    wid = work_item_id(work_name) if work_name else None
    for i in range(done):
        t = Todo(user_id=user.id, title=f"{work_name}{i}", work_item_id=wid)
        t.mark_done()
        db.session.add(t)
    for i in range(open_):
        db.session.add(Todo(user_id=user.id, title=f"未完了{i}", work_item_id=wid))
    db.session.commit()


def test_counts_only_done_todos_with_work_item(work_map):
    user = make_user()
    add_todos(user, "請求書の発行", done=6, open_=3)
    add_todos(user, None, done=4)  # 「その他」は数えない
    m = build_skill_map(user.id)
    assert m.total_done == 6
    assert m.work_counts == {work_item_id("請求書の発行"): 6}


def test_skill_counts_are_sum_of_work_items(work_map):
    user = make_user()
    add_todos(user, "請求書の発行", done=6)  # Excel・数値チェック・会計の知識
    add_todos(user, "経費精算", done=6)  # Excel・数値チェック
    m = build_skill_map(user.id)
    skills = {s.name: (s.count, s.label) for s in m.skills}
    assert skills == {
        "Excel": (12, "得意"),
        "数値チェック": (12, "得意"),
        "会計の知識": (6, "慣れている"),
    }
    assert m.skills[-1].name == "会計の知識"  # 多い順


def test_fields_show_untried_items_in_experienced_field(work_map):
    user = make_user()
    add_todos(user, "請求書の発行", done=2)
    m = build_skill_map(user.id)
    assert [f.name for f in m.fields] == ["経理"]
    items = {w.item.name: w.count for w in m.fields[0].items}
    assert items["請求書の発行"] == 2
    assert items["月次締め"] == 0


def test_other_users_todos_are_not_counted(work_map):
    alice, bob = make_user("alice"), make_user("bob")
    add_todos(alice, "請求書の発行", done=3)
    assert build_skill_map(bob.id).is_empty


def test_skills_page_empty(work_map, logged_in):
    html = logged_in.get("/skills").get_data(as_text=True)
    assert "できる仕事を増やす" in html
    assert "TODOを完了すると、ここにスキルが表示されます" in html


def test_skills_page_after_completing(work_map, logged_in):
    logged_in.post("/todos", data={"title": "請求書を作る"})
    todo = db.session.execute(db.select(Todo)).scalar_one()
    logged_in.post(f"/todos/{todo.id}/toggle")
    html = logged_in.get("/skills").get_data(as_text=True)
    assert "経験あり（1回）" in html
    assert "請求書の発行" in html
    assert "未経験" in html  # 同じ分野のまだやっていない業務


def test_skills_page_requires_login(client):
    assert client.get("/skills").status_code == 302


def test_nav_links(logged_in):
    html = logged_in.get("/").get_data(as_text=True)
    assert 'href="/skills"' in html
