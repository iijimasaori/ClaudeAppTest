"""DB のテーブルを Python のクラスとして定義する。"""
from datetime import datetime, timedelta, timezone

from flask_login import UserMixin
from werkzeug.security import check_password_hash, generate_password_hash

from .extensions import db, login_manager


def utcnow():
    """現在時刻（UTC）。SQLite はタイムゾーンを保存できないので、UTC にそろえて保存する。"""
    return datetime.now(timezone.utc).replace(tzinfo=None)


class User(UserMixin, db.Model):
    __tablename__ = "users"

    id = db.Column(db.Integer, primary_key=True)
    username = db.Column(db.String(30), unique=True, nullable=False)  # ログインID
    display_name = db.Column(db.String(50), nullable=False)  # 画面に出す名前
    password_hash = db.Column(db.String(255), nullable=False)  # パスワードはハッシュ化して保存
    share_experience = db.Column(db.Boolean, nullable=False, default=False)  # 経験をチームに公開するか
    is_admin = db.Column(db.Boolean, nullable=False, default=False)
    failed_login_count = db.Column(db.Integer, nullable=False, default=0)  # 続けてログインに失敗した回数
    locked_until = db.Column(db.DateTime, nullable=True)  # この時刻までログインできない
    # 管理者が仮パスワードを発行したら True。本人が新しいパスワードを決めるまで、ほかの画面は使えない
    must_change_password = db.Column(db.Boolean, nullable=False, default=False, server_default=db.false())
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)

    def set_password(self, password):
        self.password_hash = generate_password_hash(password)

    def check_password(self, password):
        return check_password_hash(self.password_hash, password)

    def is_locked(self):
        return self.locked_until is not None and self.locked_until > utcnow()

    def record_login_failure(self, max_failures, lock_minutes):
        """ログイン失敗を記録し、回数が上限に達したら一定時間ロックする。"""
        self.failed_login_count += 1
        if self.failed_login_count >= max_failures:
            self.locked_until = utcnow() + timedelta(minutes=lock_minutes)
            self.failed_login_count = 0

    def record_login_success(self):
        self.failed_login_count = 0
        self.locked_until = None

    def unlock(self):
        self.record_login_success()


class AdminAction(db.Model):
    """管理者の操作の記録（誰が、いつ、誰に、何をしたか）。仮パスワードそのものは記録しない。"""

    __tablename__ = "admin_actions"

    RESET_PASSWORD = "reset_password"
    LABELS = {RESET_PASSWORD: "仮パスワードを発行"}

    id = db.Column(db.Integer, primary_key=True)
    admin_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False, index=True)
    target_user_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False, index=True)
    action = db.Column(db.String(30), nullable=False)
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)

    admin = db.relationship("User", foreign_keys=[admin_id])
    target_user = db.relationship("User", foreign_keys=[target_user_id])

    @property
    def label(self):
        return self.LABELS.get(self.action, self.action)


class Todo(db.Model):
    __tablename__ = "todos"

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False, index=True)
    title = db.Column(db.String(200), nullable=False)
    due_date = db.Column(db.Date, nullable=True)  # 期限（任意）
    is_done = db.Column(db.Boolean, nullable=False, default=False)
    # 結びついた業務（「その他」は空）
    work_item_id = db.Column(db.Integer, nullable=True, index=True)
    # ユーザーが業務を自分で選び直したか（推定と違う業務を選んだら True。推定の精度の確認に使う）
    work_item_confirmed = db.Column(db.Boolean, nullable=False, default=False)
    # 提案から追加した場合の提案ID（ステップ6以降で使う）
    suggestion_id = db.Column(db.Integer, nullable=True)
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)
    completed_at = db.Column(db.DateTime, nullable=True)

    user = db.relationship("User", backref=db.backref("todos", lazy="dynamic"))
    # 既存の DB の列を変えずに済むよう、外部キーの制約はつけずに結びつける
    work_item = db.relationship(
        "WorkItem", primaryjoin="foreign(Todo.work_item_id) == WorkItem.id", viewonly=True
    )

    def mark_done(self):
        self.is_done = True
        self.completed_at = utcnow()

    def mark_undone(self):
        self.is_done = False
        self.completed_at = None

    def is_overdue(self, today):
        return not self.is_done and self.due_date is not None and self.due_date < today


# ---------------------------------------------------------------------------
# 業務マップ（app/data/work_map.json から `flask seed` で取り込む）
#
# 取り込み直しても、名前が同じものは ID を変えずに更新する（TODO との結びつきを保つため）。
# JSON から消えたものは削除せず is_active=False にする（過去の TODO の記録を残すため）。
# ---------------------------------------------------------------------------

work_item_skills = db.Table(
    "work_item_skills",
    db.Column("work_item_id", db.Integer, db.ForeignKey("work_items.id"), primary_key=True),
    db.Column("skill_id", db.Integer, db.ForeignKey("skills.id"), primary_key=True),
)


class Field(db.Model):
    """分野（経理、営業など）"""

    __tablename__ = "fields"

    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(50), unique=True, nullable=False)
    sort_order = db.Column(db.Integer, nullable=False, default=0)
    is_active = db.Column(db.Boolean, nullable=False, default=True)


class Skill(db.Model):
    """スキル（Excel、調整・段取りなど）"""

    __tablename__ = "skills"

    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(50), unique=True, nullable=False)
    sort_order = db.Column(db.Integer, nullable=False, default=0)
    is_active = db.Column(db.Boolean, nullable=False, default=True)


class WorkItem(db.Model):
    """業務（請求書の発行、月次締めなど）"""

    __tablename__ = "work_items"

    LEVELS = ("基本", "応用", "指導")

    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(100), unique=True, nullable=False)
    field_id = db.Column(db.Integer, db.ForeignKey("fields.id"), nullable=False, index=True)
    level = db.Column(db.String(10), nullable=False)  # 基本／応用／指導
    keywords = db.Column(db.JSON, nullable=False, default=list)  # 業務の推定に使う言葉
    sort_order = db.Column(db.Integer, nullable=False, default=0)
    is_active = db.Column(db.Boolean, nullable=False, default=True)

    field = db.relationship("Field", backref=db.backref("work_items", lazy="select"))
    skills = db.relationship("Skill", secondary=work_item_skills, lazy="select",
                             order_by="Skill.sort_order")
    tasks = db.relationship("WorkItemTask", back_populates="work_item", lazy="select",
                            order_by="WorkItemTask.sort_order", cascade="all, delete-orphan")


class WorkItemRelation(db.Model):
    """業務どうしの関係。発展＝一段上の業務、関連＝近い業務。"""

    __tablename__ = "work_item_relations"

    TYPES = ("発展", "関連")

    id = db.Column(db.Integer, primary_key=True)
    from_id = db.Column(db.Integer, db.ForeignKey("work_items.id"), nullable=False, index=True)
    to_id = db.Column(db.Integer, db.ForeignKey("work_items.id"), nullable=False, index=True)
    type = db.Column(db.String(10), nullable=False)

    __table_args__ = (db.UniqueConstraint("from_id", "to_id", "type"),)


class WorkItemTask(db.Model):
    """業務でよく必要になる準備・フォローアップのタスク（関連タスクの提案に使う）。"""

    __tablename__ = "work_item_tasks"

    TYPES = ("準備", "フォローアップ")

    id = db.Column(db.Integer, primary_key=True)
    work_item_id = db.Column(db.Integer, db.ForeignKey("work_items.id"), nullable=False, index=True)
    title = db.Column(db.String(200), nullable=False)
    type = db.Column(db.String(20), nullable=False)
    sort_order = db.Column(db.Integer, nullable=False, default=0)

    work_item = db.relationship("WorkItem", back_populates="tasks")


class UserInterest(db.Model):
    """ユーザーが興味のある分野（仕事の提案で加点する。プロフィール画面で選ぶ）。"""

    __tablename__ = "user_interests"

    user_id = db.Column(db.Integer, db.ForeignKey("users.id"), primary_key=True)
    field_id = db.Column(db.Integer, db.ForeignKey("fields.id"), primary_key=True)


class Suggestion(db.Model):
    """表示した提案と、ユーザーの反応の記録。提案の見直しや第2フェーズとの比較に使う。"""

    __tablename__ = "suggestions"

    KIND_RELATED_TASK = "related_task"  # 関連タスク（TODO登録時）
    KIND_WORK_IDEA = "work_idea"  # 仕事の提案（できる仕事を増やす）
    SHOWN, ADDED, DISMISSED = "shown", "added", "dismissed"

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False, index=True)
    kind = db.Column(db.String(20), nullable=False)
    mechanism = db.Column(db.String(20), nullable=False)  # はじめの一歩／発展／…／準備／フォローアップ
    work_item_id = db.Column(db.Integer, db.ForeignKey("work_items.id"), nullable=True)
    title = db.Column(db.String(200), nullable=False)  # TODOに追加するときのタイトル
    reason = db.Column(db.String(300), nullable=False, default="")  # 根拠の文言
    score = db.Column(db.Float, nullable=False, default=0)
    source = db.Column(db.String(20), nullable=False, default="rule")  # rule（第2フェーズで llm が加わる）
    status = db.Column(db.String(20), nullable=False, default=SHOWN)
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)
    responded_at = db.Column(db.DateTime, nullable=True)

    work_item = db.relationship("WorkItem")

    def respond(self, status):
        self.status = status
        self.responded_at = utcnow()


@login_manager.user_loader
def load_user(user_id):
    """セッションに保存されたユーザーIDから、ユーザーを読み込む（Flask-Login が使う）。"""
    return db.session.get(User, int(user_id))
