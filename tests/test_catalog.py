"""模型规格、价格与失败保留行为的测试。"""

import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from magpie_router.catalog import (
    model_rows,
    model_scope,
    parse_model_record,
    sync_models,
)
from magpie_router.magpie import CommandResult, MagpieError

MODEL = "codex/gpt-6.1-terra"
SPEC = """codex/gpt-6.1-terra
  context    500k               the vendor's list / models.dev
  max output 128k               the vendor's list / models.dev
  vision     on                 the vendor's list / models.dev
  reasoning  low,medium,high,xhigh,max,ultra the vendor's list / models.dev
"""
PRICE = """$1/$5 per 1M in/out · codex/gpt-6.1-terra
  · cache read $0.05, cache write $1.25
  · over 272K input tokens, the whole request: $2/$7.5 in/out, cache $0.1/$2.5
  · what its provider lists, else its maker's on models.dev
"""


class CatalogTests(unittest.TestCase):
    """覆盖解析边界、目录范围和失败时的旧值。"""

    def test_parses_tiers_cache_unknown_and_reference(self):
        """保留阶梯价格、来源和订阅参考价，未知价格不等于零。"""
        record = parse_model_record(MODEL, SPEC, PRICE)
        self.assertEqual((record.context, record.max_output, record.vision), ("500k", "128k", "on"))
        self.assertEqual(record.price_kind, "reference")
        self.assertEqual(record.price_tiers[0]["threshold"], "272K")
        self.assertEqual(record.price_tiers[0]["cache_write"], "2.5")
        self.assertIn("vendor", record.spec_sources["context"])
        unknown_spec = SPEC.replace("128k               the vendor's list / models.dev", "unknown            neither the vendor's list nor models.dev says")
        unknown = parse_model_record(MODEL, unknown_spec, MODEL + " · no price is known for it")
        self.assertEqual(unknown.max_output, "unknown")
        self.assertFalse(unknown.price_known)
        self.assertIsNone(unknown.input_price)
        zero = parse_model_record(MODEL, SPEC, PRICE.replace("$1/$5", "$0/$0"))
        self.assertTrue(zero.price_known)
        self.assertEqual(zero.input_price, "0")
        with self.assertRaises(MagpieError):
            parse_model_record(MODEL, SPEC.replace("  vision", "  unknown"), PRICE)
        with self.assertRaises(MagpieError):
            parse_model_record(MODEL, SPEC, PRICE.replace("cache read", "unrecognized cache"))

    def test_scope_preserves_context_variants_and_collapses_effort(self):
        """路由模型与可选模型合并，忽略组并保留上下文变体。"""
        output = "  group/deepseek  ignored\n  grok/grok-4.7@500k  Grok\n  codex/gpt-6.1-terra:high  Terra\n"
        with patch("magpie_router.catalog.checked_magpie", return_value=output):
            scope = model_scope()
        self.assertIn("grok/grok-4.7@500k", scope)
        self.assertIn(MODEL, scope)
        self.assertNotIn(MODEL + ":high", scope)
        self.assertNotIn("group/deepseek", scope)

    def test_failed_refresh_preserves_previous_values(self):
        """失败只更新状态和时间；后续成功可恢复当前值。"""
        with (
            tempfile.TemporaryDirectory() as directory,
            patch.dict(os.environ, {"MAGPIE_ROUTER_DB": str(Path(directory) / "test.db")}),
            patch("magpie_router.catalog.model_scope", return_value=(MODEL,)),
            patch("magpie_router.catalog.checked_magpie", return_value="1 exposed of 2"),
            patch("magpie_router.catalog.run_magpie") as run,
        ):
            run.side_effect = [CommandResult(SPEC, "", 0), CommandResult(PRICE, "", 0)]
            self.assertEqual(sync_models(), (1, 0))
            first = dict(model_rows()[0])
            self.assertEqual(first["catalog_completeness"], "partial")
            self.assertEqual(json.loads(first["price_tiers_json"])[0]["input"], "2")
            run.side_effect = [CommandResult("", "failure", 1)]
            self.assertEqual(sync_models(), (0, 1))
            stale = dict(model_rows()[0])
            self.assertEqual(stale["status"], "stale")
            self.assertEqual(stale["error_code"], "spec_command")
            self.assertEqual(stale["input_price"], first["input_price"])
            self.assertEqual(stale["fetched_at"], first["fetched_at"])
            run.side_effect = [CommandResult(SPEC, "", 0), CommandResult(PRICE, "", 0)]
            self.assertEqual(sync_models(), (1, 0))
            self.assertEqual(model_rows()[0]["status"], "current")


if __name__ == "__main__":
    unittest.main()
