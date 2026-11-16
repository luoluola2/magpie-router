"""能力证据文件的校验、梯度换算与落库测试。"""

import io
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from magpie_router.magpie import MagpieError
from magpie_router.scores import Score, format_tiers, load_scores, sync_scores


def write_scores(directory: str, payload: dict) -> Path:
    """把给定证据写入临时文件并返回路径。"""
    path = Path(directory) / "scores.json"
    path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    return path


BASE = {"model_id": "flash", "dimension": "coding", "ratio": 1.0,
        "evidence": "tb 30%", "source": "official", "measured_at": "2026-11-16"}


class ScoreTests(unittest.TestCase):
    """倍率校验、维度限制与梯度换算。"""

    def test_loads_baseline_and_scores(self):
        """正常文件返回基准与全部记录。"""
        with tempfile.TemporaryDirectory() as directory:
            path = write_scores(directory, {
                "baseline": "flash",
                "scores": [BASE, {**BASE, "model_id": "pro", "ratio": 1.3}],
            })
            baseline, scores = load_scores(path)
        self.assertEqual(baseline, "flash")
        self.assertEqual([item.model_id for item in scores], ["flash", "pro"])

    def test_rejects_missing_baseline_score(self):
        """基准模型没有证据时拒绝，避免梯度失去参照。"""
        with tempfile.TemporaryDirectory() as directory:
            path = write_scores(directory, {"baseline": "flash", "scores": []})
            with self.assertRaises(MagpieError):
                load_scores(path)

    def test_rejects_unknown_dimension_and_nonpositive_ratio(self):
        """维度必须受控，倍率必须为正。"""
        with tempfile.TemporaryDirectory() as directory:
            path = write_scores(directory, {
                "baseline": "flash",
                "scores": [BASE, {**BASE, "dimension": "speed"}],
            })
            with self.assertRaises(MagpieError):
                load_scores(path)
            path = write_scores(directory, {
                "baseline": "flash",
                "scores": [BASE, {**BASE, "model_id": "x", "ratio": 0}],
            })
            with self.assertRaises(MagpieError):
                load_scores(path)

    def test_tiers_split_by_ratio_thresholds(self):
        """梯度由倍率阈值切分，基准自身为 baseline。"""
        scores = [
            Score("flash", "coding", 1.0, "", "official", "2026-11-16"),
            Score("pro", "coding", 1.4, "", "official", "2026-11-16"),
            Score("mini", "coding", 0.5, "", "official", "2026-11-16"),
        ]
        text = format_tiers(scores, "flash")
        self.assertIn("x1.40 | strong", text)
        self.assertIn("x1.00 | baseline", text)
        self.assertIn("x0.50 | below", text)

    def test_sync_replaces_rows_and_persists_ratio(self):
        """同步是整体替换，重复执行不累积。"""
        with tempfile.TemporaryDirectory() as directory:
            database = str(Path(directory) / "db.sqlite")
            path = write_scores(directory, {"baseline": "flash", "scores": [BASE]})
            with patch.dict(os.environ, {"MAGPIE_ROUTER_DB": database}):
                self.assertEqual(sync_scores(path), ("flash", 1))
                self.assertEqual(sync_scores(path), ("flash", 1))
                from magpie_router.scores import stored_scores

                rows = stored_scores()
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["ratio"], 1.0)


if __name__ == "__main__":
    unittest.main()
