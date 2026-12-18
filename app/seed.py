"""業務マップ（JSON）のチェックと、DB への取り込み。

コマンド:
    flask --app wsgi seed                 JSON をチェックして DB に取り込む
    flask --app wsgi seed --check         チェックだけ行う（DB は変更しない）
    flask --app wsgi work-map-sheet -o X  確認用の一覧表（Markdown）を書き出す
"""
import json
from pathlib import Path

import click

from .extensions import db
from .models import Field, Skill, WorkItem, WorkItemRelation, WorkItemTask

DEFAULT_PATH = Path(__file__).parent / "data" / "work_map.json"


class WorkMapError(Exception):
    """業務マップの内容に問題があるときのエラー。errors に問題点の一覧が入る。"""

    def __init__(self, errors):
        super().__init__("\n".join(errors))
        self.errors = errors


# ---------------------------------------------------------------------------
# 読み込みとチェック
# ---------------------------------------------------------------------------

def load_work_map(path=None):
    """JSON ファイルを読み込み、チェックしてから返す。問題があれば WorkMapError。"""
    path = Path(path) if path else DEFAULT_PATH
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise WorkMapError([f"ファイルが見つかりません: {path}"])
    except json.JSONDecodeError as e:
        raise WorkMapError([f"JSON の書き方に誤りがあります（{e.lineno}行目）: {e.msg}"])
    validate_work_map(data)
    return data


def _is_text(value, max_len):
    return isinstance(value, str) and value.strip() != "" and len(value) <= max_len


def _check_name_list(data, key, max_len, errors):
    """fields / skills のような「名前の一覧」をチェックする。"""
    values = data.get(key)
    if not isinstance(values, list) or not values:
        errors.append(f"「{key}」に1件以上の名前を書いてください。")
        return set()
    seen = set()
    for v in values:
        if not _is_text(v, max_len):
            errors.append(f"「{key}」の {v!r} は、{max_len}文字以内の文字で書いてください。")
        elif v in seen:
            errors.append(f"「{key}」の「{v}」が重複しています。")
        else:
            seen.add(v)
    return seen


def validate_work_map(data):
    """業務マップの内容をチェックする。問題をまとめて WorkMapError で知らせる。"""
    errors = []
    if not isinstance(data, dict):
        raise WorkMapError(["一番外側は { } で囲んでください。"])

    fields = _check_name_list(data, "fields", 50, errors)
    skills = _check_name_list(data, "skills", 50, errors)

    items = data.get("work_items")
    if not isinstance(items, list) or not items:
        errors.append("「work_items」に1件以上の業務を書いてください。")
        raise WorkMapError(errors)

    # 先に業務名を集める（next / related で後ろの業務を指せるように）
    names = set()
    for i, item in enumerate(items, 1):
        name = item.get("name") if isinstance(item, dict) else None
        if not _is_text(name, 100):
            errors.append(f"{i}件目の業務: name を100文字以内で書いてください。")
        elif name in names:
            errors.append(f"業務「{name}」が重複しています。")
        else:
            names.add(name)

    for i, item in enumerate(items, 1):
        if not isinstance(item, dict):
            continue
        label = f"業務「{item.get('name') or f'{i}件目'}」"

        if item.get("field") not in fields:
            errors.append(f"{label}: field「{item.get('field')}」は fields にありません。")
        if item.get("level") not in WorkItem.LEVELS:
            errors.append(f"{label}: level は {'／'.join(WorkItem.LEVELS)} のどれかにしてください。")

        keywords = item.get("keywords")
        if not isinstance(keywords, list) or not keywords:
            errors.append(f"{label}: keywords に1つ以上の言葉を書いてください。")
        else:
            for k in keywords:
                if not _is_text(k, 50):
                    errors.append(f"{label}: keywords の {k!r} は50文字以内の文字にしてください。")

        item_skills = item.get("skills")
        if not isinstance(item_skills, list) or not item_skills:
            errors.append(f"{label}: skills に1つ以上のスキルを書いてください。")
        else:
            for s in item_skills:
                if s not in skills:
                    errors.append(f"{label}: スキル「{s}」は skills にありません。")

        for key in ("next", "related"):
            targets = item.get(key, [])
            if not isinstance(targets, list):
                errors.append(f"{label}: {key} は [ ] で囲んだ一覧にしてください。")
                continue
            for t in targets:
                if t == item.get("name"):
                    errors.append(f"{label}: {key} に自分自身は指定できません。")
                elif t not in names:
                    errors.append(f"{label}: {key} の「{t}」という業務はありません。")

        tasks = item.get("tasks", [])
        if not isinstance(tasks, list):
            errors.append(f"{label}: tasks は [ ] で囲んだ一覧にしてください。")
            continue
        for t in tasks:
            if not isinstance(t, dict) or not _is_text(t.get("title"), 200):
                errors.append(f"{label}: tasks の title を200文字以内で書いてください。")
            elif t.get("type") not in WorkItemTask.TYPES:
                errors.append(
                    f"{label}: タスク「{t['title']}」の type は "
                    f"{'／'.join(WorkItemTask.TYPES)} のどちらかにしてください。"
                )

    if errors:
        raise WorkMapError(errors)


# ---------------------------------------------------------------------------
# DB への取り込み
# ---------------------------------------------------------------------------

def _upsert_by_name(model, names):
    """名前の一覧どおりに登録・更新し、一覧にないものは無効にする。{名前: 行} と件数を返す。"""
    existing = {row.name: row for row in model.query.all()}
    stats = {"added": 0, "updated": 0, "deactivated": 0}
    result = {}
    for order, name in enumerate(names):
        row = existing.get(name)
        if row is None:
            row = model(name=name)
            db.session.add(row)
            stats["added"] += 1
        else:
            stats["updated"] += 1
        row.sort_order = order
        row.is_active = True
        result[name] = row
    for name, row in existing.items():
        if name not in result and row.is_active:
            row.is_active = False
            stats["deactivated"] += 1
    return result, stats


def apply_work_map(data):
    """チェック済みの業務マップを DB に反映する。全部成功するか、何も変えないかのどちらか。"""
    try:
        fields, field_stats = _upsert_by_name(Field, data["fields"])
        skills, skill_stats = _upsert_by_name(Skill, data["skills"])

        existing = {w.name: w for w in WorkItem.query.all()}
        item_stats = {"added": 0, "updated": 0, "deactivated": 0}
        items = {}
        for order, src in enumerate(data["work_items"]):
            item = existing.get(src["name"])
            if item is None:
                item = WorkItem(name=src["name"])
                db.session.add(item)
                item_stats["added"] += 1
            else:
                item_stats["updated"] += 1
            item.field = fields[src["field"]]
            item.level = src["level"]
            item.keywords = list(src["keywords"])
            item.sort_order = order
            item.is_active = True
            item.skills = [skills[s] for s in src["skills"]]
            # 関連タスクは毎回入れ替える（提案の記録はタイトルで残すので ID は保たなくてよい）
            item.tasks = [
                WorkItemTask(title=t["title"], type=t["type"], sort_order=n)
                for n, t in enumerate(src.get("tasks", []))
            ]
            items[src["name"]] = item
        for name, item in existing.items():
            if name not in items and item.is_active:
                item.is_active = False
                item_stats["deactivated"] += 1

        db.session.flush()  # 新しい業務に ID を振る

        # 業務どうしの関係も毎回入れ替える
        WorkItemRelation.query.delete()
        relation_count = 0
        for src in data["work_items"]:
            for rel_type, key in (("発展", "next"), ("関連", "related")):
                for target in src.get(key, []):
                    db.session.add(WorkItemRelation(
                        from_id=items[src["name"]].id, to_id=items[target].id, type=rel_type))
                    relation_count += 1

        db.session.commit()
    except Exception:
        db.session.rollback()
        raise

    return {
        "fields": field_stats,
        "skills": skill_stats,
        "work_items": item_stats,
        "relations": relation_count,
        "tasks": sum(len(src.get("tasks", [])) for src in data["work_items"]),
    }


# ---------------------------------------------------------------------------
# 確認用の一覧表（聞き取りシートにも使う）
# ---------------------------------------------------------------------------

def render_work_map_sheet(data):
    """業務マップを、人が確認するための Markdown の表にする。"""
    status = data.get("meta", {}).get("status", "")
    lines = [
        f"# 業務マップ 確認用一覧{'（' + status + '）' if status else ''}",
        "",
        "> このファイルは `app/data/work_map.json` から自動で作っています。直接編集しないでください。",
        "",
        "「うちである」欄に、職場で行われている業務には ○、ない業務には ×、"
        "名前や内容が少し違う業務には △ をつけ、備考に正しい名前や内容を書いてください。",
        "",
        f"- 分野：{len(data['fields'])}件　業務：{len(data['work_items'])}件　スキル：{len(data['skills'])}件",
        f"- スキルの一覧：{'、'.join(data['skills'])}",
        "",
    ]
    for field in data["fields"]:
        items = [w for w in data["work_items"] if w["field"] == field]
        lines += [
            f"## {field}（{len(items)}件）",
            "",
            "| うちである | 業務 | レベル | 使うスキル | 次に挑戦できる業務 | 関連タスク | 備考 |",
            "|:---:|---|:---:|---|---|---|---|",
        ]
        for w in items:
            tasks = "<br>".join(f"{t['title']}（{t['type']}）" for t in w.get("tasks", []))
            lines.append(
                f"|  | {w['name']} | {w['level']} | {'、'.join(w['skills'])} | "
                f"{'、'.join(w.get('next', [])) or '－'} | {tasks or '－'} |  |"
            )
        lines += [
            "",
            f"**{field}で、上の表にない業務があれば書いてください：**",
            "",
            "- ",
            "",
        ]
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# コマンド
# ---------------------------------------------------------------------------

def _print_errors(e):
    click.echo("業務マップに問題があります。取り込みは行いませんでした。", err=True)
    for msg in e.errors:
        click.echo(f"  - {msg}", err=True)


def register_commands(app):
    @app.cli.command("seed")
    @click.option("--file", "path", type=click.Path(dir_okay=False), default=None,
                  help="業務マップの JSON（省略時は app/data/work_map.json）")
    @click.option("--check", is_flag=True, help="チェックだけ行い、DB は変更しない")
    def seed(path, check):
        """業務マップを DB に取り込む（何度実行しても同じ結果になる）。"""
        try:
            data = load_work_map(path)
        except WorkMapError as e:
            _print_errors(e)
            raise SystemExit(1)

        summary = (f"分野 {len(data['fields'])}件、業務 {len(data['work_items'])}件、"
                   f"スキル {len(data['skills'])}件")
        if check:
            click.echo(f"業務マップに問題はありません（{summary}）。")
            return

        stats = apply_work_map(data)
        click.echo(f"業務マップを取り込みました（{summary}）。")
        labels = {"fields": "分野", "skills": "スキル", "work_items": "業務"}
        for key, label in labels.items():
            s = stats[key]
            click.echo(f"  {label}: 追加 {s['added']}、更新 {s['updated']}、無効化 {s['deactivated']}")
        click.echo(f"  業務どうしの関係: {stats['relations']}件、関連タスク: {stats['tasks']}件")

    @app.cli.command("work-map-sheet")
    @click.option("--file", "path", type=click.Path(dir_okay=False), default=None,
                  help="業務マップの JSON（省略時は app/data/work_map.json）")
    @click.option("-o", "--output", type=click.Path(dir_okay=False), required=True,
                  help="書き出す Markdown ファイル")
    def work_map_sheet(path, output):
        """業務マップの確認用一覧表（Markdown）を書き出す。"""
        try:
            data = load_work_map(path)
        except WorkMapError as e:
            _print_errors(e)
            raise SystemExit(1)
        Path(output).write_text(render_work_map_sheet(data) + "\n", encoding="utf-8")
        click.echo(f"確認用一覧を書き出しました: {output}")
