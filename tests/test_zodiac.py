"""達成率のバーの上を走る、干支の動物のテスト。"""
from datetime import date

import pytest
from flask import get_template_attribute

import app.todos as todos_module
from app.zodiac import ZODIAC, zodiac_of
from tests.test_week import add, jst_today


@pytest.mark.parametrize("year, key, kanji", [
    (2020, "rat", "子"), (2024, "dragon", "辰"), (2025, "snake", "巳"),
    (2026, "horse", "午"), (2027, "sheep", "未"), (2028, "monkey", "申"),
    (2031, "boar", "亥"), (2032, "rat", "子"), (2038, "horse", "午"),
])
def test_zodiac_of_year(year, key, kanji):
    z = zodiac_of(year)
    assert (z["key"], z["kanji"]) == (key, kanji)


def test_every_animal_has_its_own_drawing(app):
    with app.test_request_context():
        svg = get_template_attribute("_zodiac.html", "zodiac_svg")
        drawings = {key: str(svg(key)) for key, _, _ in ZODIAC}
    assert len(set(drawings.values())) == 12
    for key, html in drawings.items():
        assert f"zodiac-{key}" in html
        assert html.count("<ellipse") + html.count("<path") > 5, key  # 絵の中身がある
        assert "http" not in html  # 外部の画像は読み込まない


@pytest.mark.parametrize("day, key", [
    (date(2026, 12, 31), "horse"), (date(2027, 1, 1), "sheep"), (date(2027, 12, 31), "sheep"),
])
def test_animal_changes_on_new_year(logged_in, monkeypatch, day, key):
    monkeypatch.setattr(todos_module, "today", lambda: day)
    html = logged_in.get("/").get_data(as_text=True)
    assert html.count(f'class="zodiac zodiac-{key}"') == 2  # 今日と今週
    assert html.count('class="zodiac ') == 2


def test_runner_position_follows_rate(logged_in):
    add("完了", due=jst_today(), done=True)
    add("未完了", due=jst_today())
    html = logged_in.get("/").get_data(as_text=True)
    assert html.count('style="--rate: 0.5"') == 2
    assert html.count('data-rate="50"') == 2
    assert '<span class="runner" ' in html


def test_runner_rests_at_start_and_celebrates_at_goal(logged_in):
    assert logged_in.get("/").get_data(as_text=True).count('class="runner resting"') == 2
    add("完了", due=jst_today(), done=True)
    html = logged_in.get("/").get_data(as_text=True)
    assert html.count('class="runner goal"') == 2
    assert html.count('style="--rate: 1.0"') == 2
