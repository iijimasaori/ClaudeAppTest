"""ステップ8：仕事の提案のテスト。"""
from datetime import timedelta

from app.extensions import db
from app.models import Field, Suggestion, Todo, UserInterest, utcnow
from app.predictor.work_ideas import generate_ideas, record_ideas
from tests.conftest import work_item_id
from tests.test_skill_map import add_todos, make_user

# 仕組みを1つずつ確かめるため、件数の上限をゆるめた設定
ALL = {"max_ideas": 100, "max_per_mechanism": 100}


def ideas_by(user, mechanism, settings=ALL):
    return [i for i in generate_ideas(user, settings) if i.mechanism == mechanism]


def titles(ideas):
    return [i.title for i in ideas]


# --- 0 はじめの一歩 ---------------------------------------------------------------

def test_first_step_when_nothing_done(work_map):
    user = make_user()
    ideas = ideas_by(user, "はじめの一歩")
    assert ideas
    assert all(i.work_item.level == "基本" for i in ideas)
    assert len({i.work_item.field_id for i in ideas[:7]}) == 7  # 先頭は分野がばらける


def test_first_step_uses_interests(work_map):
    user = make_user()
    keiri = db.session.execute(db.select(Field).filter_by(name="経理")).scalar_one()
    db.session.add(UserInterest(user_id=user.id, field_id=keiri.id))
    db.session.commit()
    shown = generate_ideas(user)
    assert len(shown) == 5
    # 興味のある分野の基本業務が上に来る（経理の基本業務は5件以上ある）
    assert {i.work_item.field.name for i in shown} == {"経理"}
    assert shown[0].reason == "興味のある分野（経理）の基本業務です"


def test_first_step_prefers_fields_of_registered_todos(work_map):
    user = make_user()
    db.session.add(Todo(user_id=user.id, title="A社の見積", work_item_id=work_item_id("見積書の作成")))
    db.session.commit()
    ideas = ideas_by(user, "はじめの一歩")
    assert ideas[0].work_item.field.name == "営業"
    assert ideas[0].reason == "登録したTODOに多い分野（営業）の基本業務です"


def test_first_step_stops_after_first_completion(work_map):
    user = make_user()
    add_todos(user, "請求書の発行", done=1)
    assert ideas_by(user, "はじめの一歩") == []


# --- 1 発展 -----------------------------------------------------------------------

def test_growth(work_map):
    user = make_user()
    add_todos(user, "請求書の発行", done=6)
    ideas = ideas_by(user, "発展")
    assert titles(ideas) == ["入金の確認・消込に挑戦する"]
    assert ideas[0].reason == "請求書の発行を6回経験しています"


def test_growth_skips_experienced(work_map):
    user = make_user()
    add_todos(user, "請求書の発行", done=2)
    add_todos(user, "入金の確認・消込", done=1)
    assert "入金の確認・消込に挑戦する" not in titles(ideas_by(user, "発展"))
    assert "月次締めに挑戦する" in titles(ideas_by(user, "発展"))


# --- 2 応用 -----------------------------------------------------------------------

def test_apply_suggests_other_fields_using_my_skills(work_map):
    user = make_user()
    add_todos(user, "経費精算", done=12)  # Excel・数値チェック（得意）
    ideas = ideas_by(user, "応用")
    assert ideas
    assert all(i.work_item.field.name != "経理" for i in ideas)
    by_title = {i.title: i for i in ideas}
    assert by_title["営業成績の集計・分析に挑戦する"].reason == "Excel（得意）を使う業務です"


# --- 3 組み合わせ -------------------------------------------------------------------

def test_combine_requires_all_skills(work_map):
    user = make_user()
    add_todos(user, "経費精算", done=1)  # Excel・数値チェック
    ideas = ideas_by(user, "組み合わせ")
    # アンケートの集計 = Excel・データ分析 → データ分析が未経験なので出ない
    assert "アンケートの集計に挑戦する" not in titles(ideas)
    add_todos(user, "市場・競合の調査", done=1)  # 情報収集・データ分析・資料作成
    ideas = ideas_by(user, "組み合わせ")
    by_title = {i.title: i for i in ideas}
    assert by_title["アンケートの集計に挑戦する"].reason == "Excelとデータ分析の両方を経験しています"


# --- 4 改善 -----------------------------------------------------------------------

def test_improve_when_same_title_repeated(work_map):
    user = make_user()
    for _ in range(3):
        db.session.add(Todo(user_id=user.id, title="週報作成", work_item_id=work_item_id("営業日報・報告書の作成")))
    db.session.commit()
    ideas = ideas_by(user, "改善")
    assert titles(ideas) == ["「週報作成」のテンプレートを作る", "「週報作成」の手順書をまとめる"]
    assert ideas[0].reason == "「週報作成」を3回登録しています"
    assert ideas[0].work_item.name == "営業日報・報告書の作成"


def test_improve_ignores_old_todos(work_map):
    user = make_user()
    for days in (1, 70, 80):
        db.session.add(Todo(user_id=user.id, title="週報作成", created_at=utcnow() - timedelta(days=days)))
    db.session.commit()
    assert ideas_by(user, "改善") == []


# --- 5 レベルアップ ------------------------------------------------------------------

def test_level_up(work_map):
    user = make_user()
    add_todos(user, "経費精算", done=9)
    assert ideas_by(user, "レベルアップ") == []
    add_todos(user, "経費精算", done=1)
    ideas = ideas_by(user, "レベルアップ")
    assert titles(ideas) == ["経費精算のやり方を後輩に教える", "経費精算のチェック担当を引き受ける"]
    assert ideas[0].reason == "経費精算を10回経験しています"


# --- 6 チームから学ぶ -------------------------------------------------------------

def test_team_only_from_members_who_share(work_map):
    me, hidden, shared = make_user("me"), make_user("hidden"), make_user("shared")
    shared.display_name = "佐藤"
    shared.share_experience = True
    db.session.commit()
    add_todos(hidden, "見積書の作成", done=5)  # 公開していない人は出ない
    add_todos(shared, "月次締め", done=3)
    add_todos(shared, "支払処理", done=2)  # 3回未満は出ない
    ideas = ideas_by(me, "チームから学ぶ")
    assert titles(ideas) == ["月次締めに挑戦する"]
    assert ideas[0].reason == "佐藤さんが経験豊富です。教わってみては？"


# --- 選び方 -----------------------------------------------------------------------

def test_default_limits(work_map):
    user = make_user()
    add_todos(user, "請求書の発行", done=6)
    add_todos(user, "経費精算", done=12)
    ideas = generate_ideas(user)
    assert len(ideas) == 5
    # 種類が十分にあるときは、同じ仕組みは2件まで
    for m in {i.mechanism for i in ideas}:
        assert sum(1 for i in ideas if i.mechanism == m) <= 2
    assert [i.score for i in ideas] == sorted((i.score for i in ideas), reverse=True)
    assert len({i.title for i in ideas}) == len(ideas)  # 同じ提案は1回だけ


# --- 5件そろえる -------------------------------------------------------------------

def test_new_user_gets_five_ideas(work_map):
    """何もしていないユーザーでも5件出る（同じ仕組みしか当てはまらなくても補う）。"""
    assert len(generate_ideas(make_user())) == 5


def test_still_five_after_many_dismissals(work_map):
    user = make_user()
    add_todos(user, "請求書の発行", done=2)
    for _ in range(4):
        for idea in generate_ideas(user):
            db.session.add(Suggestion(user_id=user.id, kind="work_idea", mechanism=idea.mechanism,
                                      title=idea.title, status="dismissed", responded_at=utcnow()))
        db.session.commit()
    assert len(generate_ideas(user)) == 5


# --- 7 関連 / 8 視野を広げる -------------------------------------------------------

def test_related_from_experience(work_map):
    user = make_user()
    add_todos(user, "請求書の発行", done=2)  # 見積書の作成 → 請求書の発行 が「関連」（向きは問わない）
    ideas = {i.title: i for i in ideas_by(user, "関連")}
    assert ideas["見積書の作成に挑戦する"].reason == "経験した「請求書の発行」と関係の深い業務です"


def test_related_from_in_progress(work_map):
    user = make_user()
    db.session.add(Todo(user_id=user.id, title="コピー機の発注", work_item_id=work_item_id("発注・購買の手続き")))
    db.session.commit()
    ideas = {i.title: i for i in ideas_by(user, "関連")}
    assert ideas["支払処理に挑戦する"].reason == "取り組み中の「発注・購買の手続き」と関係の深い業務です"


def test_broaden_suggests_basics_of_new_fields(work_map):
    user = make_user()
    add_todos(user, "請求書の発行", done=1)
    ideas = ideas_by(user, "視野を広げる")
    assert ideas
    assert all(i.work_item.level == "基本" for i in ideas)
    assert all(i.work_item.field.name != "経理" for i in ideas)
    assert ideas[0].reason.startswith("まだ経験のない分野（")


def test_interest_raises_score(work_map):
    user = make_user()
    add_todos(user, "経費精算", done=3)
    before = {i.title: i.score for i in generate_ideas(user, ALL)}
    eigyo = db.session.execute(db.select(Field).filter_by(name="営業")).scalar_one()
    db.session.add(UserInterest(user_id=user.id, field_id=eigyo.id))
    db.session.commit()
    after = {i.title: i.score for i in generate_ideas(user, ALL)}
    assert after["見積書の作成に挑戦する"] == before["見積書の作成に挑戦する"] + 3


def test_excludes_open_todo_and_its_work_item(work_map):
    user = make_user()
    add_todos(user, "請求書の発行", done=1)
    db.session.add(Todo(user_id=user.id, title="入金チェック", work_item_id=work_item_id("入金の確認・消込")))
    db.session.commit()
    assert "入金の確認・消込に挑戦する" not in titles(generate_ideas(user, ALL))


def test_dismissed_is_hidden_for_90_days(work_map):
    user = make_user()
    add_todos(user, "請求書の発行", done=1)
    title = "入金の確認・消込に挑戦する"
    s = Suggestion(user_id=user.id, kind="work_idea", mechanism="発展", title=title,
                   status="dismissed", responded_at=utcnow() - timedelta(days=10))
    db.session.add(s)
    db.session.commit()
    assert title not in titles(generate_ideas(user, ALL))
    s.responded_at = utcnow() - timedelta(days=91)
    db.session.commit()
    assert title in titles(generate_ideas(user, ALL))


def test_record_reuses_unanswered(work_map):
    user = make_user()
    ideas = generate_ideas(user)
    first = record_ideas(user.id, ideas)
    second = record_ideas(user.id, generate_ideas(user))
    assert [s.id for s in first] == [s.id for s in second]
    assert db.session.execute(db.select(db.func.count()).select_from(Suggestion)).scalar() == len(ideas)


# --- 画面 -------------------------------------------------------------------------

def test_skills_page_shows_ideas_and_add(work_map, logged_in):
    html = logged_in.get("/skills").get_data(as_text=True)
    assert "こういう仕事もできるんじゃない？" in html
    assert "はじめの一歩" in html
    assert "やってみる → TODOに追加" in html

    s = db.session.execute(db.select(Suggestion).order_by(Suggestion.id)).scalars().first()
    html = logged_in.post(f"/suggestions/{s.id}/add", follow_redirects=True).get_data(as_text=True)
    assert f"「{s.title}」をTODOに追加しました。" in html
    assert "こういう仕事もできるんじゃない？" in html  # 同じページに戻る
    todo = db.session.execute(db.select(Todo).filter_by(title=s.title)).scalar_one()
    assert todo.suggestion_id == s.id
    assert todo.work_item_id == s.work_item_id


def test_skills_page_dismiss(work_map, logged_in):
    logged_in.get("/skills")
    s = db.session.execute(db.select(Suggestion).order_by(Suggestion.id)).scalars().first()
    html = logged_in.post(f"/suggestions/{s.id}/dismiss", follow_redirects=True).get_data(as_text=True)
    assert s.title not in html
    db.session.refresh(s)
    assert s.status == "dismissed"


def test_skills_page_without_work_map(logged_in):
    html = logged_in.get("/skills").get_data(as_text=True)
    assert "今は提案がありません" in html
