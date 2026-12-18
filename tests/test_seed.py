"""業務マップのチェックと取り込みのテスト。"""
import copy
import json

import pytest

from app.models import Field, Skill, Todo, User, WorkItem, WorkItemRelation, WorkItemTask
from app.seed import (
    WorkMapError,
    apply_work_map,
    load_work_map,
    render_work_map_sheet,
    validate_work_map,
)
from app.extensions import db

SMALL_MAP = {
    "fields": ["経理", "営業"],
    "skills": ["Excel", "数値チェック", "調整"],
    "work_items": [
        {
            "name": "請求書の発行",
            "field": "経理",
            "level": "基本",
            "keywords": ["請求書", "請求"],
            "skills": ["Excel", "数値チェック"],
            "next": ["月次締め"],
            "related": ["見積書の作成"],
            "tasks": [
                {"title": "請求金額を確認する", "type": "準備"},
                {"title": "入金予定を登録する", "type": "フォローアップ"},
            ],
        },
        {
            "name": "月次締め",
            "field": "経理",
            "level": "応用",
            "keywords": ["月次", "締め"],
            "skills": ["Excel", "数値チェック", "調整"],
            "next": [],
            "tasks": [],
        },
        {
            "name": "見積書の作成",
            "field": "営業",
            "level": "基本",
            "keywords": ["見積"],
            "skills": ["Excel"],
        },
    ],
}


def small_map():
    return copy.deepcopy(SMALL_MAP)


def errors_of(data):
    with pytest.raises(WorkMapError) as e:
        validate_work_map(data)
    return e.value.errors


# --- 本物の業務マップ ---------------------------------------------------------

def test_real_work_map_is_valid():
    data = load_work_map()
    assert len(data["fields"]) >= 5
    assert 50 <= len(data["work_items"]) <= 100
    assert 15 <= len(data["skills"]) <= 25


def test_real_work_map_every_field_has_all_levels():
    """どの分野にも 基本・応用・指導 がそろっている（提案が行き止まりにならないように）。"""
    data = load_work_map()
    for field in data["fields"]:
        levels = {w["level"] for w in data["work_items"] if w["field"] == field}
        assert levels == {"基本", "応用", "指導"}, field


def test_real_work_map_every_skill_is_used_and_items_have_tasks():
    data = load_work_map()
    used = {s for w in data["work_items"] for s in w["skills"]}
    assert used == set(data["skills"])
    for w in data["work_items"]:
        types = {t["type"] for t in w["tasks"]}
        assert types == {"準備", "フォローアップ"}, w["name"]
        # 指導以外の業務は、次に挑戦できる業務がある
        if w["level"] != "指導":
            assert w["next"], w["name"]


# --- チェック ------------------------------------------------------------------

def test_valid_small_map_passes():
    validate_work_map(small_map())


def test_unknown_field_skill_and_next_are_reported_together():
    data = small_map()
    data["work_items"][0]["field"] = "人事"
    data["work_items"][0]["skills"].append("英語")
    data["work_items"][0]["next"] = ["存在しない業務"]
    errors = errors_of(data)
    assert len(errors) == 3
    assert any("人事" in e for e in errors)
    assert any("英語" in e for e in errors)
    assert any("存在しない業務" in e for e in errors)


def test_duplicate_names_are_rejected():
    data = small_map()
    data["skills"].append("Excel")
    data["work_items"].append(copy.deepcopy(data["work_items"][1]))
    errors = errors_of(data)
    assert any("Excel" in e and "重複" in e for e in errors)
    assert any("月次締め" in e and "重複" in e for e in errors)


def test_bad_level_task_type_and_empty_keywords_are_rejected():
    data = small_map()
    data["work_items"][0]["level"] = "上級"
    data["work_items"][0]["tasks"][0]["type"] = "あとで"
    data["work_items"][1]["keywords"] = []
    errors = errors_of(data)
    assert len(errors) == 3


def test_self_reference_is_rejected():
    data = small_map()
    data["work_items"][1]["next"] = ["月次締め"]
    assert any("自分自身" in e for e in errors_of(data))


def test_broken_json_file_is_reported(tmp_path):
    path = tmp_path / "broken.json"
    path.write_text('{"fields": [', encoding="utf-8")
    with pytest.raises(WorkMapError) as e:
        load_work_map(path)
    assert "JSON" in e.value.errors[0]


# --- 取り込み ------------------------------------------------------------------

def test_apply_creates_everything(app):
    stats = apply_work_map(small_map())
    assert stats["work_items"]["added"] == 3
    assert Field.query.count() == 2
    assert Skill.query.count() == 3

    item = WorkItem.query.filter_by(name="請求書の発行").one()
    assert item.field.name == "経理"
    assert item.level == "基本"
    assert item.keywords == ["請求書", "請求"]
    assert [s.name for s in item.skills] == ["Excel", "数値チェック"]
    assert [(t.title, t.type) for t in item.tasks] == [
        ("請求金額を確認する", "準備"),
        ("入金予定を登録する", "フォローアップ"),
    ]

    monthly = WorkItem.query.filter_by(name="月次締め").one()
    estimate = WorkItem.query.filter_by(name="見積書の作成").one()
    relations = {(r.from_id, r.to_id, r.type) for r in WorkItemRelation.query.all()}
    assert relations == {(item.id, monthly.id, "発展"), (item.id, estimate.id, "関連")}


def test_apply_twice_gives_same_result_and_keeps_ids(app):
    apply_work_map(small_map())
    ids = {w.name: w.id for w in WorkItem.query.all()}
    stats = apply_work_map(small_map())
    assert stats["work_items"] == {"added": 0, "updated": 3, "deactivated": 0}
    assert {w.name: w.id for w in WorkItem.query.all()} == ids
    assert WorkItemRelation.query.count() == 2
    assert WorkItemTask.query.count() == 2


def test_reapply_updates_and_deactivates_but_keeps_todo_link(app):
    apply_work_map(small_map())
    estimate = WorkItem.query.filter_by(name="見積書の作成").one()

    # 見積書の作成に結びついた TODO がある状態で、業務マップから消す
    user = User(username="taro", display_name="山田太郎")
    user.set_password("password123")
    db.session.add(user)
    db.session.flush()
    db.session.add(Todo(user_id=user.id, title="A社の見積", work_item_id=estimate.id))
    db.session.commit()

    data = small_map()
    data["work_items"] = data["work_items"][:2]
    data["work_items"][0]["related"] = []
    data["work_items"][0]["keywords"] = ["請求書", "請求", "インボイス"]
    data["work_items"][0]["tasks"] = [{"title": "宛名を確認する", "type": "準備"}]
    data["skills"].remove("調整")
    data["work_items"][1]["skills"].remove("調整")
    stats = apply_work_map(data)

    assert stats["work_items"]["deactivated"] == 1
    assert stats["skills"]["deactivated"] == 1
    db.session.refresh(estimate)
    assert estimate.is_active is False
    assert Todo.query.one().work_item_id == estimate.id  # TODO との結びつきは残る

    invoice = WorkItem.query.filter_by(name="請求書の発行").one()
    assert invoice.keywords == ["請求書", "請求", "インボイス"]
    assert [t.title for t in invoice.tasks] == ["宛名を確認する"]
    assert WorkItemTask.query.count() == 1  # 古いタスクは消える
    assert WorkItemRelation.query.count() == 1

    # 業務マップに戻せば、同じ ID のまま有効に戻る
    apply_work_map(small_map())
    db.session.refresh(estimate)
    assert estimate.is_active is True


def test_apply_real_work_map(app):
    data = load_work_map()
    stats = apply_work_map(data)
    assert WorkItem.query.filter_by(is_active=True).count() == len(data["work_items"])
    assert stats["tasks"] == WorkItemTask.query.count()


# --- コマンドと確認用一覧 -------------------------------------------------------

def test_seed_command(app):
    runner = app.test_cli_runner()
    result = runner.invoke(args=["seed"])
    assert result.exit_code == 0, result.output
    assert "取り込みました" in result.output
    assert WorkItem.query.count() > 0


def test_seed_command_check_does_not_change_db(app):
    result = app.test_cli_runner().invoke(args=["seed", "--check"])
    assert result.exit_code == 0
    assert "問題はありません" in result.output
    assert WorkItem.query.count() == 0


def test_seed_command_with_errors_changes_nothing(app, tmp_path):
    data = small_map()
    data["work_items"][0]["field"] = "人事"
    path = tmp_path / "bad.json"
    path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    result = app.test_cli_runner().invoke(args=["seed", "--file", str(path)])
    assert result.exit_code == 1
    assert "人事" in result.output
    assert WorkItem.query.count() == 0


def test_work_map_sheet(app, tmp_path):
    text = render_work_map_sheet(small_map())
    assert "## 経理（2件）" in text
    assert "| 請求書の発行 | 基本 | Excel、数値チェック | 月次締め |" in text

    out = tmp_path / "sheet.md"
    result = app.test_cli_runner().invoke(args=["work-map-sheet", "-o", str(out)])
    assert result.exit_code == 0, result.output
    assert "うちである" in out.read_text(encoding="utf-8")
