"""［できる仕事を増やす］ページ：スキルマップと仕事の提案。"""
from flask import Blueprint, current_app, render_template
from flask_login import current_user, login_required

from .predictor.skill_map import build_skill_map
from .predictor.work_ideas import generate_ideas, record_ideas

bp = Blueprint("skills", __name__)


@bp.route("/skills")
@login_required
def index():
    levels = current_app.config["SKILL_LEVELS"]
    skill_map = build_skill_map(current_user.id, levels)
    # ページを開くたびに計算する（ルールによる計算なので一瞬で終わる）。表示した提案は記録する
    ideas = generate_ideas(current_user, current_app.config["WORK_IDEA_SETTINGS"], levels)
    suggestions = record_ideas(current_user.id, ideas)
    return render_template("skills/index.html", skill_map=skill_map, suggestions=suggestions)
