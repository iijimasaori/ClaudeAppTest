"""トップページの「完了済み」を折りたためる表示のテスト。"""
from tests.test_week import add


def done_part(html):
    start = html.index('class="card done-card"')
    return html[start:html.index("</section>", start)]


def test_done_list_is_collapsed_by_default(logged_in):
    add("終わった1", done=True)
    add("終わった2", done=True)
    add("まだのもの")
    html = logged_in.get("/").get_data(as_text=True)
    part = done_part(html)
    # 閉じた状態（open なし）で、件数は見出しに出る
    assert '<details class="done-section" data-remember="done-list">' in part
    assert "完了済み <span class=\"count\">2件</span>" in part
    # 中身はページにある（開けば見える）
    assert "終わった1" in part and "終わった2" in part
    assert "まだのもの" not in part


def test_no_done_todos(logged_in):
    part = done_part(logged_in.get("/").get_data(as_text=True))
    assert "done-section" not in part
    assert "完了したTODOはまだありません。" in part


def test_uncomplete_from_collapsed_list_still_works(logged_in):
    todo = add("戻すもの", done=True)
    response = logged_in.post(f"/todos/{todo.id}/toggle")
    assert response.status_code == 302
    html = logged_in.get("/").get_data(as_text=True)
    assert "戻すもの" not in done_part(html)
