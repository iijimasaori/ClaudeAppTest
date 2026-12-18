"""入力フォームの定義。入力チェック（バリデーション）もここで行う。"""
from flask_wtf import FlaskForm
from wtforms import (
    BooleanField,
    DateField,
    PasswordField,
    SelectField,
    SelectMultipleField,
    StringField,
    SubmitField,
)
from wtforms.widgets import CheckboxInput, ListWidget
from wtforms.validators import DataRequired, EqualTo, Length, Optional, Regexp, ValidationError

from .extensions import db
from .models import User


class RegisterForm(FlaskForm):
    username = StringField(
        "ユーザー名（ログインID）",
        validators=[
            DataRequired("ユーザー名を入力してください。"),
            Length(3, 30, "ユーザー名は3〜30文字で入力してください。"),
            Regexp(r"^[A-Za-z0-9_-]+$", message="ユーザー名は半角英数字・-・_ で入力してください。"),
        ],
    )
    display_name = StringField(
        "表示名",
        validators=[
            DataRequired("表示名を入力してください。"),
            Length(max=50, message="表示名は50文字以内で入力してください。"),
        ],
    )
    password = PasswordField(
        "パスワード",
        validators=[
            DataRequired("パスワードを入力してください。"),
            Length(8, 128, "パスワードは8文字以上で入力してください。"),
        ],
    )
    password_confirm = PasswordField(
        "パスワード（確認）",
        validators=[EqualTo("password", "パスワードが一致しません。")],
    )
    submit = SubmitField("登録する")

    def validate_username(self, field):
        exists = db.session.execute(
            db.select(User).filter_by(username=field.data)
        ).scalar_one_or_none()
        if exists:
            raise ValidationError("このユーザー名はすでに使われています。")


class TodoForm(FlaskForm):
    title = StringField(
        "TODO",
        validators=[
            DataRequired("TODOの内容を入力してください。"),
            Length(max=200, message="TODOは200文字以内で入力してください。"),
        ],
    )
    due_date = DateField("期限", validators=[Optional()], format="%Y-%m-%d")
    # 選択肢は画面を出すときに業務マップから作る（todos.work_item_choices）。
    # 送られてきた値は todos.resolve_work_item で確かめる（業務マップにない値は「自動で判定」扱い）
    work_item = SelectField("業務", choices=[], validate_choice=False)
    submit = SubmitField("保存")

    def validate_title(self, field):
        # 前後の空白を取り除き、空白だけの入力を防ぐ
        field.data = (field.data or "").strip()
        if not field.data:
            raise ValidationError("TODOの内容を入力してください。")


class LoginForm(FlaskForm):
    username = StringField("ユーザー名", validators=[DataRequired("ユーザー名を入力してください。")])
    password = PasswordField("パスワード", validators=[DataRequired("パスワードを入力してください。")])
    submit = SubmitField("ログイン")


class MultiCheckboxField(SelectMultipleField):
    """選択肢をチェックボックスで並べる複数選択。"""

    widget = ListWidget(prefix_label=False)
    option_widget = CheckboxInput()


class ProfileForm(FlaskForm):
    display_name = StringField(
        "表示名",
        validators=[
            DataRequired("表示名を入力してください。"),
            Length(max=50, message="表示名は50文字以内で入力してください。"),
        ],
    )
    # 選択肢は画面を出すときに分野から作る（profile.field_choices）
    interests = MultiCheckboxField("興味のある分野", coerce=int, choices=[])
    share_experience = BooleanField("自分の経験（業務と回数）をチームに公開する")
    submit = SubmitField("保存する")

    def validate_display_name(self, field):
        field.data = (field.data or "").strip()
        if not field.data:
            raise ValidationError("表示名を入力してください。")


class PasswordChangeForm(FlaskForm):
    current_password = PasswordField(
        "今のパスワード", validators=[DataRequired("今のパスワードを入力してください。")]
    )
    new_password = PasswordField(
        "新しいパスワード",
        validators=[
            DataRequired("新しいパスワードを入力してください。"),
            Length(8, 128, "パスワードは8文字以上で入力してください。"),
        ],
    )
    new_password_confirm = PasswordField(
        "新しいパスワード（確認）",
        validators=[EqualTo("new_password", "パスワードが一致しません。")],
    )
    submit = SubmitField("パスワードを変更する")
