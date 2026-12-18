"""提案の共通の形。ルールでも、第2フェーズの LLM でも、この形で返す。"""
from dataclasses import dataclass
from typing import Optional

from ..models import WorkItem


@dataclass
class Idea:
    mechanism: str  # はじめの一歩／発展／応用／組み合わせ／改善／レベルアップ／チームから学ぶ
    title: str  # ［やってみる］で TODO に追加するときのタイトル
    reason: str  # 根拠の文言
    work_item: Optional[WorkItem] = None
    score: float = 0.0
    source: str = "rule"
