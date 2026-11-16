"""读取人工维护的能力证据，按基准换算梯度并写入 SQLite。

倍率由人给出：不同榜单的量表无法直接相除，程序只负责校验、换算梯度并落库。
"""

from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass
from pathlib import Path

from .magpie import MagpieError
from .paths import config_dir
from .store import connect, initialize

DIMENSIONS = ("coding", "reasoning", "vision")
# 相对基准的倍率决定梯度；阈值只是起点，改池仍需人工批准。
TIERS = ((1.15, "strong"), (0.85, "baseline"), (0.0, "below"))


@dataclass(frozen=True)
class Score:
    """一条能力证据：某模型在某一维度相对基准的倍率及来源。"""

    model_id: str
    dimension: str
    ratio: float
    evidence: str
    source: str
    measured_at: str


def scores_path() -> Path:
    """能力证据的唯一来源；随仓库跟踪，便于审阅历史变化。"""
    return config_dir() / "scores.json"


def load_scores(path: Path | None = None) -> tuple[str, list[Score]]:
    """读取并校验证据文件，返回基准模型与全部记录。"""
    target = path or scores_path()
    try:
        payload = json.loads(target.read_text(encoding="utf-8"))
    except FileNotFoundError as error:
        raise MagpieError(f"能力证据文件不存在：{target}") from error
    except json.JSONDecodeError as error:
        raise MagpieError(f"能力证据文件无法解析：{error}") from error
    baseline = payload.get("baseline")
    if not isinstance(baseline, str) or not baseline:
        raise MagpieError("能力证据缺少 baseline。")
    scores = []
    for index, item in enumerate(payload.get("scores") or []):
        try:
            score = Score(
                model_id=str(item["model_id"]),
                dimension=str(item["dimension"]),
                ratio=float(item["ratio"]),
                evidence=str(item["evidence"]),
                source=str(item["source"]),
                measured_at=str(item["measured_at"]),
            )
        except (KeyError, TypeError, ValueError) as error:
            raise MagpieError(f"第 {index + 1} 条能力证据不完整：{error}") from error
        if score.dimension not in DIMENSIONS:
            raise MagpieError(f"{score.model_id} 的维度无法识别：{score.dimension}")
        if score.ratio <= 0.0:
            raise MagpieError(f"{score.model_id} 的倍率应为正数。")
        scores.append(score)
    if not any(item.model_id == baseline for item in scores):
        raise MagpieError(f"基准模型 {baseline} 没有能力证据。")
    return baseline, scores


def sync_scores(path: Path | None = None) -> tuple[str, int]:
    """把证据文件整体写入 model_scores，文件即事实来源。"""
    baseline, scores = load_scores(path)
    with connect(initialize()) as connection:
        connection.execute("DELETE FROM model_scores")
        connection.executemany(
            "INSERT INTO model_scores (model_id, dimension, ratio, evidence, source, measured_at) VALUES (?, ?, ?, ?, ?, ?)",
            [
                (
                    item.model_id,
                    item.dimension,
                    item.ratio,
                    item.evidence,
                    item.source,
                    item.measured_at,
                )
                for item in scores
            ],
        )
    return baseline, len(scores)


def format_tiers(scores: list[Score], baseline: str) -> str:
    """按维度输出相对基准的倍率与梯度；基准模型恒为 1.0。"""
    lines = [f"基准：{baseline}（倍率为该模型相对基准的能力估计）"]
    for dimension in DIMENSIONS:
        rows = sorted(
            (item for item in scores if item.dimension == dimension),
            key=lambda item: item.ratio,
            reverse=True,
        )
        if not rows:
            continue
        lines.append("")
        lines.append("## " + dimension)
        for item in rows:
            tier = next(name for limit, name in TIERS if item.ratio >= limit)
            lines.append(
                f"{item.model_id} | x{item.ratio:.2f} | {tier} | "
                f"{item.source} | {item.measured_at}"
            )
            lines.append(f"  证据：{item.evidence}")
    return "\n".join(lines)


def stored_scores() -> list[sqlite3.Row]:
    """回读已写入的能力证据，供只读查询。"""
    with connect(initialize()) as connection:
        return connection.execute(
            "SELECT * FROM model_scores ORDER BY dimension, ratio DESC"
        ).fetchall()
