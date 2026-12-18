"""未完了 TODO を期限ごとにまとめる表示のテスト。"""
from datetime import date, timedelta
from types import SimpleNamespace

from app.todos import group_open_todos
from tests.test_week import add, jst_today


def todo(title, due=None):
    return SimpleNamespace(title=title, due_date=due)


def groups_of(todos, current):
    return {g["key"]: [t.title for t in g["todos"]] for g in group_open_todos(todos, current)}


def test_grouping_on_a_wednesday():
    wed = date(2026, 12, 9)  # 水曜日。今週は 12/7（月）〜 12/13（日）
    todos = [
        todo("先週", date(2026, 12, 4)),
        todo("昨日", date(2026, 12, 8)),
        todo("今日", wed),
        todo("明日", date(2026, 12, 10)),
        todo("日曜", date(2026, 12, 13)),
        todo("来週の月曜", date(2026, 12, 14)),
        todo("来月", date(2027, 1, 20)),
        todo("期限なし"),
    ]
    assert groups_of(todos, wed) == {
        "overdue": ["先週", "昨日"],
        "today": ["今日"],
        "this_week": ["明日", "日曜"],
        "later": ["来週の月曜", "来月"],
        "no_due": ["期限なし"],
    }


def test_sunday_has_no_this_week_group():
    sun = date(2026, 12, 13)
    groups = groups_of([todo("明日（来週の月曜）", date(2026, 12, 14))], sun)
    assert groups == {"later": ["明日（来週の月曜）"]}


def test_empty_groups_are_omitted_and_order_is_fixed():
    wed = date(2026, 12, 9)
    result = group_open_todos([todo("期限なし"), todo("期限切れ", date(2026, 12, 1))], wed)
    assert [g["key"] for g in result] == ["overdue", "no_due"]
    assert [g["open"] for g in result] == [True, False]


def test_first_group_opens_when_nothing_else_is_open():
    wed = date(2026, 12, 9)
    only_no_due = group_open_todos([todo("いつか"), todo("そのうち")], wed)
    assert [(g["key"], g["open"]) for g in only_no_due] == [("no_due", True)]
    later_and_no_due = group_open_todos([todo("いつか"), todo("来月", date(2027, 1, 5))], wed)
    assert [(g["key"], g["open"]) for g in later_and_no_due] == [("later", True), ("no_due", False)]


def test_page_shows_groups(logged_in):
    today = jst_today()
    add("今日やる", due=today)
    add("期限切れのもの", due=today - timedelta(days=1))
    add("ずっと先", due=today + timedelta(days=30))
    add("いつか")
    add("終わったもの", due=today, done=True)

    html = logged_in.get("/").get_data(as_text=True)
    assert '<details class="todo-group group-overdue" open>' in html
    assert '<details class="todo-group group-today" open>' in html
    assert '<details class="todo-group group-later">' in html  # 最初は閉じている
    assert '<details class="todo-group group-no_due">' in html
    assert "group-this_week" not in html or today.weekday() != 6
    # 順番：期限切れ → 今日 → 来週以降 → 期限なし
    order = [html.index(s) for s in ("期限切れのもの", "今日やる", "ずっと先", "いつか")]
    assert order == sorted(order)
    # 完了済みはまとまりの外（完了済みの欄）に出る
    assert html.index("終わったもの") > html.index("いつか")
    assert "未完了 <span class=\"count\">4件</span>" in html


def test_no_open_todos_message(logged_in):
    html = logged_in.get("/").get_data(as_text=True)
    assert "未完了のTODOはありません。" in html
    assert "todo-group" not in html
