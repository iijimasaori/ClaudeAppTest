"""TODOの登録・一覧・編集・削除・完了のテスト。"""
from datetime import date, timedelta

from app.extensions import db
from app.models import Todo

from .conftest import login, register


def all_todos():
    return db.session.execute(db.select(Todo).order_by(Todo.id)).scalars().all()


def add(client, title, due_date=""):
    return client.post("/todos", data={"title": title, "due_date": due_date})


def test_TODOを登録すると一覧に表示される(logged_in):
    res = add(logged_in, "請求書を作る", "2026-12-31")
    assert res.status_code == 302

    todo = all_todos()[0]
    assert todo.title == "請求書を作る"
    assert todo.due_date == date(2026, 12, 31)
    assert todo.is_done is False

    html = logged_in.get("/").get_data(as_text=True)
    assert "請求書を作る" in html
    assert "2026/12/31" in html


def test_期限なしでも登録できる(logged_in):
    add(logged_in, "メールを返す")
    assert all_todos()[0].due_date is None


def test_空のTODOは登録できない(logged_in):
    add(logged_in, "   ")
    assert all_todos() == []
    assert "TODOの内容を入力してください" in logged_in.get("/").get_data(as_text=True)


def test_200文字を超えるTODOは登録できない(logged_in):
    add(logged_in, "あ" * 201)
    assert all_todos() == []


def test_未完了は期限が近い順で期限なしは最後(logged_in):
    add(logged_in, "期限なし")
    add(logged_in, "来週", (date.today() + timedelta(days=7)).isoformat())
    add(logged_in, "明日", (date.today() + timedelta(days=1)).isoformat())

    html = logged_in.get("/").get_data(as_text=True)
    # 上に出る「登録しました」のメッセージを除き、一覧の部分だけで順番を確かめる
    todo_list = html.split('class="todo-list"', 1)[1]
    assert todo_list.index("明日") < todo_list.index("来週") < todo_list.index("期限なし")


def test_期限切れが表示される(logged_in):
    add(logged_in, "過ぎたTODO", (date.today() - timedelta(days=3)).isoformat())
    assert "期限切れ" in logged_in.get("/").get_data(as_text=True)


def test_完了と未完了を切り替えられる(logged_in):
    add(logged_in, "資料を印刷する")
    todo = all_todos()[0]

    logged_in.post(f"/todos/{todo.id}/toggle")
    assert todo.is_done is True
    assert todo.completed_at is not None

    logged_in.post(f"/todos/{todo.id}/toggle")
    assert todo.is_done is False
    assert todo.completed_at is None


def test_編集できる(logged_in):
    add(logged_in, "古いタイトル")
    todo = all_todos()[0]

    assert logged_in.get(f"/todos/{todo.id}/edit").status_code == 200
    res = logged_in.post(
        f"/todos/{todo.id}/edit", data={"title": "新しいタイトル", "due_date": "2027-01-15"}
    )
    assert res.status_code == 302
    assert todo.title == "新しいタイトル"
    assert todo.due_date == date(2027, 1, 15)


def test_削除できる(logged_in):
    add(logged_in, "消すTODO")
    todo_id = all_todos()[0].id
    logged_in.post(f"/todos/{todo_id}/delete")
    assert all_todos() == []


def test_他の人のTODOは見えないし操作できない(client):
    # 1人目がTODOを登録
    register(client, username="owner")
    login(client, username="owner")
    add(client, "持ち主のTODO")
    client.post("/logout")
    todo_id = all_todos()[0].id

    # 2人目でログイン
    register(client, username="other")
    login(client, username="other")

    assert "持ち主のTODO" not in client.get("/").get_data(as_text=True)
    assert client.get(f"/todos/{todo_id}/edit").status_code == 404
    assert client.post(f"/todos/{todo_id}/edit", data={"title": "乗っ取り"}).status_code == 404
    assert client.post(f"/todos/{todo_id}/toggle").status_code == 404
    assert client.post(f"/todos/{todo_id}/delete").status_code == 404

    todo = all_todos()[0]
    assert todo.title == "持ち主のTODO"
    assert todo.is_done is False


def test_ログインしていないとTODOを登録できない(client):
    res = add(client, "ログインなし")
    assert res.status_code == 302
    assert "/login" in res.headers["Location"]
    assert all_todos() == []


def test_記号を含むタイトルはエスケープされる(logged_in):
    add(logged_in, "<script>alert('x')</script>")
    html = logged_in.get("/").get_data(as_text=True)
    assert "<script>alert" not in html
    assert "&lt;script&gt;" in html
