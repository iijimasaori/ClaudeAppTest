"""週のタスク（カレンダー表示）のテスト。"""
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from app.extensions import db
from app.models import Todo, User
from tests.conftest import login, register


def jst_today():
    return datetime.now(ZoneInfo("Asia/Tokyo")).date()


def monday_of(d):
    return d - timedelta(days=d.weekday())


def me():
    return db.session.execute(db.select(User).filter_by(username="taro")).scalar_one()


def add(title, due=None, done=False, completed_at=None, user=None):
    todo = Todo(user_id=(user or me()).id, title=title, due_date=due)
    if done:
        todo.mark_done()
        if completed_at:
            todo.completed_at = completed_at
    db.session.add(todo)
    db.session.commit()
    return todo


def calendar_part(html):
    """カレンダー部分だけを取り出す（期限切れの一覧と分けて確かめるため）。"""
    start = html.index('class="week-grid"')
    return html[start:html.index("</ol>", start)]


def test_requires_login(client):
    assert client.get("/week").status_code == 302


def test_this_week_page(logged_in):
    html = logged_in.get("/week").get_data(as_text=True)
    monday = monday_of(jst_today())
    assert "今週のタスク" in html
    assert f"{monday.strftime('%Y/%m/%d')}（月）" in html
    assert html.count('class="week-day-head"') == 7
    assert '<span class="today-badge">今日</span>' in html
    assert "今週に戻る" not in html


def test_nav_has_week_link(logged_in):
    html = logged_in.get("/").get_data(as_text=True)
    assert 'href="/week">今週のタスク</a>' in html


def test_todos_are_shown_on_due_date(logged_in):
    monday = date(2026, 12, 7)
    add("水曜の打ち合わせ", due=monday + timedelta(days=2))
    add("翌週のタスク", due=monday + timedelta(days=7))
    add("期限なし未完了")

    html = calendar_part(logged_in.get("/week?date=2026-12-07").get_data(as_text=True))
    assert "水曜の打ち合わせ" in html
    assert "翌週のタスク" not in html
    assert "期限なし未完了" not in html
    # 水曜日の欄に入っている
    wednesday = html.index("12/9</span>")
    thursday = html.index("12/10</span>")
    assert wednesday < html.index("水曜の打ち合わせ") < thursday

    html = calendar_part(logged_in.get("/week?date=2026-12-14").get_data(as_text=True))
    assert "翌週のタスク" in html


def test_done_without_due_is_shown_on_completed_day_in_jst(logged_in):
    # UTC 12/9 16:00 ＝ 日本時間 12/10 1:00 → 12/10（木）に表示される
    add("夜中に完了", done=True, completed_at=datetime(2026, 12, 9, 16, 0))
    html = calendar_part(logged_in.get("/week?date=2026-12-07").get_data(as_text=True))
    assert html.index("12/10</span>") < html.index("夜中に完了") < html.index("12/11</span>")
    assert 'class="week-todo done"' in html


def test_any_date_shows_its_week(logged_in):
    html = logged_in.get("/week?date=2026-12-10").get_data(as_text=True)  # 木曜日
    assert "2026/12/07（月）〜 12/13（日）" in html
    assert 'href="/week?date=2026-11-30"' in html  # 前の週
    assert 'href="/week?date=2026-12-14"' in html  # 次の週
    if monday_of(jst_today()) != date(2026, 12, 7):
        assert "今週に戻る" in html


def test_bad_dates_fall_back_to_this_week(logged_in):
    monday = monday_of(jst_today()).strftime("%Y/%m/%d")
    for value in ("abc", "2026-13-01", "0001-01-01", "9999-12-31"):
        html = logged_in.get(f"/week?date={value}").get_data(as_text=True)
        assert f"{monday}（月）" in html, value


def test_overdue_section_only_on_this_week(logged_in):
    monday = monday_of(jst_today())
    add("先週の締め切り", due=monday - timedelta(days=3))
    add("先週に完了済み", due=monday - timedelta(days=3), done=True)

    html = logged_in.get("/week").get_data(as_text=True)
    assert "先週までに期限が切れた未完了のTODO" in html
    assert "先週の締め切り" in html
    assert "先週に完了済み" not in html

    html = logged_in.get(f"/week?date={(monday + timedelta(days=7)).isoformat()}").get_data(as_text=True)
    assert "先週までに期限が切れた未完了のTODO" not in html


def test_toggle_returns_to_week(logged_in):
    todo = add("完了にする", due=date(2026, 12, 8))
    response = logged_in.post(f"/todos/{todo.id}/toggle", data={"next": "/week?date=2026-12-07"})
    assert response.headers["Location"].endswith("/week?date=2026-12-07")
    db.session.refresh(todo)
    assert todo.is_done


def test_toggle_never_redirects_outside(logged_in):
    todo = add("外へ飛ばさない")
    for bad in ("//evil.example.com", "/\\evil.example.com", "https://evil.example.com"):
        response = logged_in.post(f"/todos/{todo.id}/toggle", data={"next": bad})
        assert response.headers["Location"] == "/", bad


def test_toggle_without_next_returns_to_list(logged_in):
    todo = add("一覧から")
    response = logged_in.post(f"/todos/{todo.id}/toggle")
    assert response.headers["Location"] == "/"


def test_other_users_todos_are_not_shown(client):
    register(client, username="alice", display_name="Alice")
    alice = db.session.execute(db.select(User).filter_by(username="alice")).scalar_one()
    add("アリスの予定", due=date(2026, 12, 8), user=alice)
    register(client)
    login(client)
    html = client.get("/week?date=2026-12-07").get_data(as_text=True)
    assert "アリスの予定" not in html


def test_title_is_escaped(logged_in):
    add("<script>alert(1)</script>", due=date(2026, 12, 8))
    html = logged_in.get("/week?date=2026-12-07").get_data(as_text=True)
    assert "<script>alert(1)</script>" not in html
    assert "&lt;script&gt;" in html
