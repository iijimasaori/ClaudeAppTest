"""トップページの達成率のテスト。"""
import re
from datetime import timedelta

from app.extensions import db
from app.models import User
from app.todos import progress_summary
from tests.conftest import login, register
from tests.test_week import add, jst_today, monday_of


def by_label(user_id):
    return {p["label"]: p for p in progress_summary(user_id)}


def taro():
    return db.session.execute(db.select(User).filter_by(username="taro")).scalar_one()


def test_no_todos(logged_in):
    p = by_label(taro().id)
    assert set(p) == {"今日", "今週"}
    assert all(v["rate"] is None and v["total"] == 0 for v in p.values())
    html = logged_in.get("/").get_data(as_text=True)
    assert "今日の達成率" in html
    assert '<a href="/week">今週</a>の達成率' in html
    assert html.count("予定なし") == 2


def test_overall_rate_is_not_shown(logged_in):
    add("完了済み", done=True)
    html = logged_in.get("/").get_data(as_text=True)
    assert "これまで全体" not in html


def test_rates(logged_in):
    today = jst_today()
    monday = monday_of(today)
    other_day = monday if today != monday else monday + timedelta(days=1)

    add("今日・完了", due=today, done=True)
    add("今日・未完了", due=today)
    add("今週の別の日・完了", due=other_day, done=True)
    add("期限なし・今日完了", done=True)  # 完了した日（今日）の分に数える
    add("期限なし・未完了")  # 今日・今週には数えない
    add("先週・未完了", due=monday - timedelta(days=1))

    p = by_label(taro().id)
    assert (p["今日"]["done"], p["今日"]["total"], p["今日"]["rate"]) == (2, 3, 67)
    assert (p["今週"]["done"], p["今週"]["total"], p["今週"]["rate"]) == (3, 4, 75)

    html = logged_in.get("/").get_data(as_text=True)
    assert re.search(r"67<small>%</small>", html)
    assert "2 / 3件 完了" in html


def test_complete_style_at_100(logged_in):
    add("全部終わった", due=jst_today(), done=True)
    html = logged_in.get("/").get_data(as_text=True)
    assert 'class="progress-rate complete">100' in html


def test_only_own_todos(client):
    register(client, username="alice", display_name="Alice")
    alice = db.session.execute(db.select(User).filter_by(username="alice")).scalar_one()
    add("アリスの完了", due=jst_today(), done=True, user=alice)
    register(client)
    login(client)
    assert by_label(taro().id)["今日"]["total"] == 0
