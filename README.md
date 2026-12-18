# TODO管理アプリ

TODOを管理しながら、スキルマップで「自分のできる仕事」を可視化し、新しい仕事を提案するWebアプリです。

設計は次の文書を参照してください。
- [第1フェーズ：スキルマップ方式](docs/phase1-skillmap.md)
- [第2フェーズ：ローカルLLM（Ollama）導入](docs/phase2-ollama.md)

## 必要なもの

- Docker Desktop
- Git

## 起動方法

1. 設定ファイルを作る

   ```powershell
   Copy-Item .env.example .env
   ```

   `.env` の `SECRET_KEY` を、ランダムな長い文字列に書き換えます。

2. 起動する

   ```powershell
   docker compose up -d --build
   ```

3. ブラウザで http://localhost:8000 を開く

4. 「ユーザー登録」からアカウントを作る

   **最初に登録した人が管理者になります。** 管理者になる人が最初に登録してください。

## よく使うコマンド

| やりたいこと | コマンド |
|---|---|
| 起動 | `docker compose up -d --build` |
| 停止 | `docker compose down` |
| ログを見る | `docker compose logs -f web` |
| 状態を見る | `docker compose ps` |

## 業務マップの更新

業務マップは [app/data/work_map.json](app/data/work_map.json) にあります（今は一般的な事務職の業務をもとにした**仮**のものです）。
JSON を編集したら、次のどれかを行います。

| やりたいこと | コマンド |
|---|---|
| 書き方に誤りがないかチェックする | `docker compose run --rm --no-deps web flask --app wsgi seed --check` |
| DB に取り込む（起動時にも自動で取り込みます） | `docker compose up -d --build` |
| 確認用一覧（[docs/work-map-check.md](docs/work-map-check.md)）を作り直す | `docker compose run --rm --no-deps -v "${PWD}/docs:/out" web flask --app wsgi work-map-sheet -o /out/work-map-check.md` |

- 名前が同じ業務は、取り込み直しても同じものとして扱います（TODO との結びつきは保たれます）
- **業務の名前を変えると、別の業務として扱われます。** 古い名前の業務は削除されず「使わない」状態になります
- JSON に誤りがあると、取り込みもアプリの起動も行わず、問題点を表示します

## テストの実行

コンテナの中でテストを実行します（テスト用のDBはメモリ上に作るので、本番のデータには影響しません）。

```powershell
docker compose run --rm --no-deps web sh -c "pip install --user -q --no-warn-script-location -r requirements-dev.txt && python -m pytest -q"
```

## フォルダ構成

```
app/            アプリ本体
  __init__.py     アプリの生成と設定
  extensions.py   DB・ログイン管理・CSRF対策の準備
  models.py       DB のテーブル定義
  forms.py        入力フォームと入力チェック
  auth.py         ユーザー登録・ログイン・ログアウト
  todos.py        TODOの登録・一覧・編集・削除・完了（業務の推定・関連タスクの表示）、今週のタスク（カレンダー）
  skills.py       できる仕事を増やす（スキルマップ・仕事の提案）
  suggestions.py  提案への反応（追加・不要）
  profile.py      プロフィール（表示名・興味のある分野・経験の公開・パスワード変更）
  admin.py        管理者画面（「その他」のTODO・提案への反応・ユーザー一覧）
  zodiac.py       その年の干支（達成率のバーの上を走る動物）
  predictor/      推定と提案の仕組み
    estimator.py    TODO → 業務の推定（Janome）
    related_tasks.py 関連タスクの提案
    skill_map.py    業務・スキルの経験回数の集計
    work_ideas.py   仕事の提案（7つの仕組みと点数）
  main.py         動作確認用（/health）
  seed.py         業務マップのチェック・取り込み・確認用一覧の作成
  data/work_map.json  業務マップ
  templates/      画面の HTML
  static/         CSS・JavaScript
tests/          テスト
data/           DB ファイル（Git に含めない）
docs/           設計書、業務マップの確認用一覧
wsgi.py         gunicorn から読み込まれる入口
Dockerfile      コンテナの作り方
docker-compose.yml  コンテナの起動設定
```
