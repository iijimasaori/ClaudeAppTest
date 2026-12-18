"""ステップ5：TODO → 業務の推定と、業務の選択欄のテスト。"""
import pytest

from app.extensions import db
from app.models import Todo
from app.predictor.estimator import estimate, extract_nouns
from tests.conftest import login, register, work_item_id


def test_extract_nouns_joins_compound_nouns():
    nouns = extract_nouns("請求書を作る")
    assert "請求書" in nouns


@pytest.mark.parametrize(
    "title, expected",
    [
        ("請求書を作る", "請求書の発行"),
        ("A社の見積を作成", "見積書の作成"),
        ("先月分の経費精算", "経費精算"),
        ("定例の議事録をまとめる", "会議の準備・議事録作成"),
        ("ＰＣのセットアップ", "PC・アカウントの準備"),  # 全角でも当たる
        ("週報を書く", "営業日報・報告書の作成"),
        ("会議室を予約する", "会議室・社用車の予約管理"),
        ("契約の確認", "契約書・社内文書の管理"),  # 「契約」が「契約書」の一部
        ("月次の締め作業", "月次締め"),
        ("忘年会の幹事", "社内行事の企画・運営"),
        # 追加した分野
        ("A社への発注", "発注・購買の手続き"),
        ("月末の棚卸", "在庫の管理・棚卸"),
        ("NDAの確認", "契約内容の審査"),
        ("お客様からの問い合わせに回答", "問い合わせ対応"),
        ("クレームの電話対応", "クレーム対応"),
        ("製品の検品", "品質チェック・検品"),
        ("不良の原因を調べる", "不良の原因分析・対策"),
        ("パソコンの問い合わせ（IT問い合わせ）", "ITの問い合わせ対応"),
    ],
)
def test_estimate_real_work_map(work_map, title, expected):
    guess = estimate(title)
    assert guess is not None, title
    assert guess.work_item.name == expected


def test_every_keyword_estimates_its_own_work_item(work_map):
    """業務マップのどのキーワードも、その業務として推定される（キーワードの取り合いがない）。

    業務マップを直したときにこのテストが失敗したら、キーワードが別の業務とぶつかっている。
    """
    from app.seed import load_work_map

    wrong = []
    for item in load_work_map()["work_items"]:
        for kw in item["keywords"]:
            for title in (kw, f"{kw}の対応をする"):
                guess = estimate(title)
                name = guess.work_item.name if guess else "その他"
                if name != item["name"]:
                    wrong.append(f"{title} → {name}（正しくは {item['name']}）")
    assert wrong == []


def test_partial_matches_do_not_pile_up(work_map):
    """「顧客」は、部分一致がたくさんある「顧客情報の管理」ではなく、キーワードそのものの業務になる。"""
    assert estimate("顧客").work_item.name == "顧客への連絡・フォロー"


@pytest.mark.parametrize("title", ["猫の餌を買う", "", "   "])
def test_estimate_returns_none_when_nothing_matches(work_map, title):
    assert estimate(title) is None


def test_estimate_ignores_inactive_items(work_map):
    from app.models import WorkItem

    item = db.session.get(WorkItem, work_item_id("請求書の発行"))
    item.is_active = False
    db.session.commit()
    guess = estimate("請求書を作る")
    assert guess is None or guess.work_item.name != "請求書の発行"


# --- 推定 API ------------------------------------------------------------------

def test_estimate_api(work_map, logged_in):
    data = logged_in.get("/todos/estimate?title=請求書を作る").get_json()
    assert data == {"work_item_id": work_item_id("請求書の発行"), "name": "請求書の発行"}
    assert logged_in.get("/todos/estimate?title=猫").get_json() == {"work_item_id": None, "name": None}


def test_estimate_api_requires_login(work_map, client):
    response = client.get("/todos/estimate?title=請求書")
    assert response.status_code == 302


# --- 登録 ----------------------------------------------------------------------

def only_todo():
    return db.session.execute(db.select(Todo)).scalar_one()


def test_create_auto_uses_estimate(work_map, logged_in):
    response = logged_in.post("/todos", data={"title": "請求書を作る", "work_item": "auto"},
                              follow_redirects=True)
    assert "（業務：請求書の発行）" in response.get_data(as_text=True)
    todo = only_todo()
    assert todo.work_item_id == work_item_id("請求書の発行")
    assert todo.work_item_confirmed is False


def test_create_without_select_uses_estimate(work_map, logged_in):
    logged_in.post("/todos", data={"title": "請求書を作る"})
    assert only_todo().work_item_id == work_item_id("請求書の発行")


def test_create_same_as_estimate_is_not_marked_changed(work_map, logged_in):
    logged_in.post("/todos", data={"title": "請求書を作る", "work_item": work_item_id("請求書の発行")})
    assert only_todo().work_item_confirmed is False


def test_create_with_other_choice_is_marked_changed(work_map, logged_in):
    logged_in.post("/todos", data={"title": "請求書を作る", "work_item": work_item_id("月次締め")})
    todo = only_todo()
    assert todo.work_item_id == work_item_id("月次締め")
    assert todo.work_item_confirmed is True


def test_create_as_other(work_map, logged_in):
    logged_in.post("/todos", data={"title": "請求書を作る", "work_item": "other"})
    todo = only_todo()
    assert todo.work_item_id is None
    assert todo.work_item_confirmed is True


def test_create_unmatched_title_is_other(work_map, logged_in):
    response = logged_in.post("/todos", data={"title": "猫の餌を買う", "work_item": "auto"},
                              follow_redirects=True)
    assert "（業務：その他）" in response.get_data(as_text=True)
    assert only_todo().work_item_id is None


def test_create_with_unknown_id_falls_back_to_estimate(work_map, logged_in):
    logged_in.post("/todos", data={"title": "請求書を作る", "work_item": "99999"})
    assert only_todo().work_item_id == work_item_id("請求書の発行")


def test_index_shows_work_item_select_and_tag(work_map, logged_in):
    logged_in.post("/todos", data={"title": "請求書を作る"})
    html = logged_in.get("/").get_data(as_text=True)
    assert '<select name="work_item"' in html
    assert '<optgroup label="経理">' in html
    assert '<span class="work-tag">請求書の発行</span>' in html


# --- 編集 ----------------------------------------------------------------------

def test_edit_changes_work_item(work_map, logged_in):
    logged_in.post("/todos", data={"title": "請求書を作る"})
    todo = only_todo()
    html = logged_in.get(f"/todos/{todo.id}/edit").get_data(as_text=True)
    assert f'<option value="{todo.work_item_id}" selected>' in html

    logged_in.post(f"/todos/{todo.id}/edit",
                   data={"title": "請求書を作る", "work_item": work_item_id("月次締め")})
    db.session.refresh(todo)
    assert todo.work_item_id == work_item_id("月次締め")
    assert todo.work_item_confirmed is True


def test_edit_to_other_and_without_select_keeps(work_map, logged_in):
    logged_in.post("/todos", data={"title": "請求書を作る"})
    todo = only_todo()
    logged_in.post(f"/todos/{todo.id}/edit", data={"title": "請求書を作る（修正）"})
    db.session.refresh(todo)
    assert todo.work_item_id == work_item_id("請求書の発行")
    assert todo.work_item_confirmed is False

    logged_in.post(f"/todos/{todo.id}/edit", data={"title": "請求書を作る", "work_item": "other"})
    db.session.refresh(todo)
    assert todo.work_item_id is None


def test_work_item_tag_is_escaped(app, client):
    """業務名はエスケープして表示する（業務マップに記号が入っても安全）。"""
    from app.seed import apply_work_map

    apply_work_map({
        "fields": ["分野"],
        "skills": ["スキル"],
        "work_items": [{"name": "<b>業務</b>", "field": "分野", "level": "基本",
                        "keywords": ["テスト"], "skills": ["スキル"]}],
    })
    register(client)
    login(client)
    client.post("/todos", data={"title": "テストする"})
    html = client.get("/").get_data(as_text=True)
    assert "&lt;b&gt;業務&lt;/b&gt;" in html
    assert "<b>業務</b>" not in html
