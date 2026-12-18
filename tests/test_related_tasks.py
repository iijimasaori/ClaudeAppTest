"""ステップ6：関連タスクの提案のテスト。"""
from app.extensions import db
from app.models import Suggestion, Todo, WorkItem
from app.predictor.related_tasks import related_tasks_for
from tests.conftest import login, register, work_item_id


def suggestions(status=None):
    query = db.select(Suggestion).order_by(Suggestion.id)
    if status:
        query = query.filter_by(status=status)
    return db.session.execute(query).scalars().all()


def test_related_tasks_shown_after_create(work_map, logged_in):
    html = logged_in.post("/todos", data={"title": "請求書を作る"}, follow_redirects=True).get_data(as_text=True)
    assert "こんなタスクもどうですか？" in html
    assert "請求金額を確認する" in html
    assert "（準備）" in html
    assert "入金予定を登録する" in html
    assert "（フォローアップ）" in html

    shown = suggestions()
    assert [s.title for s in shown] == ["請求金額を確認する", "入金予定を登録する"]
    assert all(s.kind == "related_task" and s.status == "shown" and s.source == "rule" for s in shown)
    assert shown[0].mechanism == "準備"
    assert shown[0].work_item_id == work_item_id("請求書の発行")


def test_reload_does_not_record_twice(work_map, logged_in):
    logged_in.post("/todos", data={"title": "請求書を作る"})
    logged_in.get("/")
    logged_in.get("/")
    assert len(suggestions()) == 2


def test_no_related_tasks_for_other(work_map, logged_in):
    html = logged_in.post("/todos", data={"title": "猫の餌を買う"}, follow_redirects=True).get_data(as_text=True)
    assert "こんなタスクもどうですか？" not in html
    assert suggestions() == []


def test_add_related_task(work_map, logged_in):
    logged_in.post("/todos", data={"title": "請求書を作る"})
    s = suggestions()[0]
    html = logged_in.post(f"/suggestions/{s.id}/add", follow_redirects=True).get_data(as_text=True)
    assert "「請求金額を確認する」をTODOに追加しました。" in html

    added = db.session.execute(db.select(Todo).filter_by(title="請求金額を確認する")).scalar_one()
    assert added.work_item_id == work_item_id("請求書の発行")
    assert added.suggestion_id == s.id
    db.session.refresh(s)
    assert s.status == "added" and s.responded_at is not None

    # 回答した提案は消え、残りの提案はまだ表示される
    assert html.count("＋追加") == 1
    assert "入金予定を登録する" in html


def test_add_twice_does_not_duplicate(work_map, logged_in):
    logged_in.post("/todos", data={"title": "請求書を作る"})
    s = suggestions()[0]
    logged_in.post(f"/suggestions/{s.id}/add")
    logged_in.post(f"/suggestions/{s.id}/add")
    assert db.session.execute(
        db.select(db.func.count()).select_from(Todo).filter_by(title="請求金額を確認する")
    ).scalar() == 1


def test_dismissed_task_is_not_suggested_again(work_map, logged_in):
    logged_in.post("/todos", data={"title": "請求書を作る"})
    s = suggestions()[0]
    html = logged_in.post(f"/suggestions/{s.id}/dismiss", follow_redirects=True).get_data(as_text=True)
    assert "請求金額を確認する" not in html
    db.session.refresh(s)
    assert s.status == "dismissed"

    html = logged_in.post("/todos", data={"title": "B社の請求書"}, follow_redirects=True).get_data(as_text=True)
    assert "入金予定を登録する" in html
    assert "請求金額を確認する" not in html


def test_task_already_in_open_todos_is_not_suggested(work_map, logged_in):
    logged_in.post("/todos", data={"title": "入金予定を登録する", "work_item": "other"})
    logged_in.post("/todos", data={"title": "請求書を作る"})
    titles = [s.title for s in suggestions()]
    assert "入金予定を登録する" not in titles
    assert "請求金額を確認する" in titles


def test_prep_and_follow_up_alternate_and_max_three(work_map, app):
    item = db.session.get(WorkItem, work_item_id("社内行事の企画・運営"))  # 準備2件・フォローアップ1件
    tasks = related_tasks_for(user_id=1, work_item=item)
    assert [t.type for t in tasks] == ["準備", "フォローアップ", "準備"]


def test_cannot_respond_to_others_suggestion(work_map, client):
    register(client, username="alice", display_name="Alice")
    login(client, username="alice")
    client.post("/todos", data={"title": "請求書を作る"})
    s = suggestions()[0]
    client.post("/logout")

    register(client, username="bob", display_name="Bob")
    login(client, username="bob")
    assert client.post(f"/suggestions/{s.id}/add").status_code == 404
    assert client.post(f"/suggestions/{s.id}/dismiss").status_code == 404
    db.session.refresh(s)
    assert s.status == "shown"


def test_suggestion_actions_require_login(work_map, client):
    assert client.post("/suggestions/1/add").status_code == 302
