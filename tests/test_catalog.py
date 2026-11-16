"""模型本体与供应商报价两张表的解析、分组、迁移与失败保留测试。"""

import json
import os
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from magpie_router.catalog import (
    ModelScope,
    _spec_rank,
    model_id_for,
    model_rows,
    model_scope,
    offer_rows,
    parse_model_price,
    parse_offer_record,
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
OFFICIAL = "deepseek/deepseek-flash"
OFFICIAL_SPEC = """deepseek/deepseek-flash
  context    1048576            the vendor's list
  max output 393216             the vendor's list
  vision     on                 the vendor's list
  reasoning  none,low,high,max  the vendor's list
"""
OFFICIAL_PRICE = """$0.15/$0.6 per 1M in/out · deepseek/deepseek-flash
  · cache read $0.003, cache write $0
  · what its provider lists, else its maker's on models.dev
"""
RELAY = "workbuddy/deepseek-v4.1-flash"
RELAY_SPEC = """workbuddy/deepseek-v4.1-flash
  context    1M                 neither the vendor's list nor models.dev says
  max output 128k               neither the vendor's list nor models.dev says
  vision     off                yours
  reasoning  low,high           yours
"""
RELAY_PRICE = RELAY + " · no price is known for it"


class CatalogTests(unittest.TestCase):
    """覆盖解析边界、目录范围、模型分组和失败时的旧值。"""

    def test_parses_tiers_cache_unknown_and_reference(self):
        """保留阶梯价格、来源和订阅参考价，未知价格不等于零。"""
        record = parse_offer_record(MODEL, SPEC, PRICE)
        self.assertEqual((record.offer_id, record.model_id), (MODEL, "gpt-6.1-terra"))
        self.assertEqual(
            (record.context, record.max_output, record.vision), ("500k", "128k", "on")
        )
        self.assertEqual(record.price_kind, "reference")
        self.assertEqual(record.price_tiers[0]["threshold"], "272K")
        self.assertEqual(record.price_tiers[0]["cache_write"], "2.5")
        self.assertIn("vendor", record.spec_sources["context"])
        unknown_spec = SPEC.replace(
            "128k               the vendor's list / models.dev",
            "unknown            neither the vendor's list nor models.dev says",
        )
        unknown = parse_offer_record(
            MODEL, unknown_spec, MODEL + " · no price is known for it"
        )
        self.assertEqual(unknown.max_output, "unknown")
        self.assertFalse(unknown.price_known)
        self.assertIsNone(unknown.input_price)
        zero = parse_offer_record(MODEL, SPEC, PRICE.replace("$1/$5", "$0/$0"))
        self.assertTrue(zero.price_known)
        self.assertEqual(zero.input_price, "0")
        with self.assertRaises(MagpieError):
            parse_offer_record(MODEL, SPEC.replace("  vision", "  unknown"), PRICE)
        with self.assertRaises(MagpieError):
            parse_offer_record(
                MODEL, SPEC, PRICE.replace("cache read", "unrecognized cache")
            )

    def test_aliases_keep_explicit_grouping(self):
        """同一模型的多个供应商路径归到规范模型，未登记路径不自动归并。"""
        self.assertEqual(model_id_for(OFFICIAL), "deepseek-v4.1-flash")
        self.assertEqual(model_id_for(RELAY), "deepseek-v4.1-flash")
        self.assertEqual(model_id_for("grok/grok-4.7@500k"), "grok-4.7")
        self.assertEqual(
            model_id_for("new-provider/new-model"), "new-provider/new-model"
        )

    def test_scope_preserves_context_variants_and_collapses_effort(self):
        """路由模型与可选模型合并，忽略组并保留上下文变体。"""
        output = (
            "Routing groups\n"
            "  group/deepseek  ignored\n"
            "  grok/grok-4.7@500k  Grok\n"
            "  codex/gpt-6.1-terra:high  Terra\n"
            "https://api.example.com/v1\n"
        )
        with (
            patch("magpie_router.catalog.checked_magpie", return_value=output),
            patch(
                "magpie_router.catalog.load_spec",
                return_value=SimpleNamespace(groups=()),
            ),
        ):
            scope = model_scope()
        self.assertIsInstance(scope, ModelScope)
        self.assertTrue(scope.complete)
        self.assertEqual(scope.reason, "")
        self.assertIn("grok/grok-4.7@500k", scope.offers)
        self.assertIn(MODEL, scope.offers)
        self.assertNotIn(MODEL + ":high", scope.offers)
        self.assertNotIn("group/deepseek", scope.offers)

    def test_two_tables_group_offers_and_record_overrides(self):
        """模型表只存最完整规格，供应商表保留差异和各自报价。"""
        with (
            tempfile.TemporaryDirectory() as directory,
            patch.dict(
                os.environ, {"MAGPIE_ROUTER_DB": str(Path(directory) / "test.db")}
            ),
            patch(
                "magpie_router.catalog.model_scope",
                return_value=ModelScope((OFFICIAL, RELAY), True),
            ),
            patch(
                "magpie_router.catalog.checked_magpie", return_value="2 exposed of 2"
            ),
            patch("magpie_router.catalog.run_magpie") as run,
        ):
            run.side_effect = [
                CommandResult(OFFICIAL_SPEC, "", 0),
                CommandResult(OFFICIAL_PRICE, "", 0),
                CommandResult(RELAY_SPEC, "", 0),
                CommandResult(RELAY_PRICE, "", 0),
            ]
            self.assertEqual(sync_models(), (2, 0))
            models = model_rows()
            offers = {row["offer_id"]: dict(row) for row in offer_rows()}
            self.assertEqual(
                [row["model_id"] for row in models], ["deepseek-v4.1-flash"]
            )
            self.assertEqual(
                (models[0]["context"], models[0]["max_output"], models[0]["vision"]),
                ("1048576", "393216", "on"),
            )
            self.assertEqual(len(offers), 2)
            self.assertEqual(models[0]["context_tokens"], 1048576)
            self.assertEqual(models[0]["max_output_tokens"], 393216)
            self.assertEqual(offers[RELAY]["context_tokens"], 1000000)
            self.assertEqual(offers[OFFICIAL]["context_override"], None)
            self.assertEqual(offers[RELAY]["context_override"], "1M")
            self.assertEqual(offers[RELAY]["vision_override"], "off")
            self.assertEqual(offers[OFFICIAL]["input_price"], "0.15")
            self.assertEqual(offers[OFFICIAL]["price_kind"], "usage")
            self.assertFalse(offers[RELAY]["price_known"])
            self.assertEqual(offers[RELAY]["price_kind"], "unknown")
            self.assertEqual(json.loads(offers[OFFICIAL]["price_tiers_json"]), [])

    def test_new_offers_map_to_their_underlying_model(self):
        """新增路径按模型本体归并，避免用 offer 路径冒充模型行。"""
        self.assertEqual(model_id_for("opencode-go/qwen4-max"), "qwen4-max")
        self.assertEqual(
            model_id_for("trae-cn/deepseek-v4.1-flash-max"), "deepseek-v4.1-flash"
        )
        self.assertEqual(model_id_for("workbuddy/hy4flash-free"), "hy4flash")
        self.assertEqual(model_id_for("workbuddy/kimi-k3.1-pro"), "kimi-k3.1-pro")

    def test_failed_refresh_preserves_previous_values(self):
        """失败只更新状态和时间；后续成功可恢复当前值。"""
        with (
            tempfile.TemporaryDirectory() as directory,
            patch.dict(
                os.environ, {"MAGPIE_ROUTER_DB": str(Path(directory) / "test.db")}
            ),
            patch(
                "magpie_router.catalog.model_scope",
                return_value=ModelScope((MODEL,), True),
            ),
            patch(
                "magpie_router.catalog.checked_magpie", return_value="1 exposed of 2"
            ),
            patch("magpie_router.catalog.run_magpie") as run,
        ):
            run.side_effect = [CommandResult(SPEC, "", 0), CommandResult(PRICE, "", 0)]
            self.assertEqual(sync_models(), (1, 0))
            first = dict(offer_rows()[0])
            self.assertEqual(first["catalog_completeness"], "partial")
            self.assertEqual(json.loads(first["price_tiers_json"])[0]["input"], "2")
            run.side_effect = [CommandResult("", "failure", 1)]
            self.assertEqual(sync_models(), (0, 1))
            stale = dict(offer_rows()[0])
            self.assertEqual(stale["status"], "stale")
            self.assertIn("spec_command", stale["error_code"])
            self.assertIn("exit 1", stale["error_code"])
            self.assertIn("failure", stale["error_code"])
            self.assertNotEqual(stale["error_code"], "spec_command")
            self.assertEqual(stale["input_price"], first["input_price"])
            self.assertEqual(stale["fetched_at"], first["fetched_at"])
            self.assertEqual(model_rows()[0]["context"], "500k")
            run.side_effect = [CommandResult(SPEC, "", 0), CommandResult(PRICE, "", 0)]
            self.assertEqual(sync_models(), (1, 0))
            self.assertEqual(offer_rows()[0]["status"], "current")

    def test_incomplete_lists_keep_absent_offers_and_models_stale(self):
        """清单截断、缺结尾、含坏行或供应商目录 partial 时保留缺席旧值。"""
        model_line = f"  {MODEL}  Terra\n"
        footer = "https://api.example.com/v1\n"
        whole = "Routing groups\n" + model_line + f"  {OFFICIAL}  Flash\n" + footer
        cases = {
            "truncated_head": (model_line + footer, "2 exposed of 2"),
            "missing_footer": ("Routing groups\n" + model_line, "2 exposed of 2"),
            "unparsable_line": (
                "Routing groups\n"
                + model_line
                + "  workbuddy/deepseek-v4.1-flash broken\n"
                + footer,
                "2 exposed of 2",
            ),
            "partial_providers": (
                "Routing groups\n" + model_line + footer,
                "1 exposed of 2",
            ),
        }
        for name, (broken, providers) in cases.items():
            with (
                self.subTest(case=name),
                tempfile.TemporaryDirectory() as directory,
                patch.dict(
                    os.environ,
                    {"MAGPIE_ROUTER_DB": str(Path(directory) / "test.db")},
                ),
                patch(
                    "magpie_router.catalog.load_spec",
                    return_value=SimpleNamespace(groups=()),
                ),
                patch("magpie_router.catalog.checked_magpie") as checked,
                patch("magpie_router.catalog.run_magpie") as run,
            ):
                checked.side_effect = [whole, "2 exposed of 2", broken, providers]
                run.side_effect = [
                    CommandResult(SPEC, "", 0),
                    CommandResult(PRICE, "", 0),
                    CommandResult(OFFICIAL_SPEC, "", 0),
                    CommandResult(OFFICIAL_PRICE, "", 0),
                ]
                self.assertEqual(sync_models(), (2, 0))
                before = {row["offer_id"]: dict(row) for row in offer_rows()}
                run.side_effect = [
                    CommandResult(SPEC, "", 0),
                    CommandResult(PRICE, "", 0),
                ]
                self.assertEqual(sync_models(), (1, 1))
                offers = {row["offer_id"]: dict(row) for row in offer_rows()}
                self.assertIn(OFFICIAL, offers)
                self.assertEqual(offers[OFFICIAL]["status"], "stale")
                self.assertIn("scope_incomplete", offers[OFFICIAL]["error_code"])
                self.assertEqual(
                    offers[OFFICIAL]["input_price"],
                    before[OFFICIAL]["input_price"],
                )
                self.assertEqual(
                    offers[OFFICIAL]["fetched_at"], before[OFFICIAL]["fetched_at"]
                )
                self.assertIn(
                    "deepseek-v4.1-flash",
                    [row["model_id"] for row in model_rows()],
                )

    def test_price_title_matches_exact_offer_path(self):
        """价格标题须精确匹配完整路径，前缀相同或带尾注的路径不能串用。"""
        self.assertTrue(parse_model_price(MODEL, PRICE)[2])
        for wrong in (MODEL + "-ultra", MODEL + " extra", "x/" + MODEL):
            with self.subTest(wrong=wrong):
                foreign = PRICE.replace(MODEL, wrong)
                with self.assertRaises(MagpieError):
                    parse_model_price(MODEL, foreign)
                with self.assertRaises(MagpieError):
                    parse_offer_record(MODEL, SPEC, foreign)

    def test_spec_rank_prefers_known_fields(self):
        """已知字段数优先，1M/unknown/unknown 不能压过 500k/128k/on。"""
        with closing(sqlite3.connect(":memory:")) as connection:
            connection.row_factory = sqlite3.Row
            connection.execute(
                "CREATE TABLE specs "
                "(context TEXT, max_output TEXT, vision TEXT, reasoning TEXT)"
            )
            connection.executemany(
                "INSERT INTO specs VALUES (?, ?, ?, ?)",
                [
                    ("500k", "128k", "on", "low,high"),
                    ("1M", "unknown", "unknown", "unknown"),
                ],
            )
            known, bigger = connection.execute("SELECT * FROM specs").fetchall()
        self.assertGreater(_spec_rank(known), _spec_rank(bigger))

    def test_command_failures_keep_redacted_diagnostics(self):
        """非零退出与超时都写入脱敏诊断，不复制凭据或本机路径。"""
        secret = "sk-verysecret-token-123"
        failures = {
            "nonzero_exit": CommandResult(
                "",
                f"cli failed {secret} NODE_EXTRA_CA_CERTS=C:\\certs\\proxy.pem",
                2,
            ),
            "timeout": MagpieError(
                f"无法执行 magpie model spec {MODEL}：timed out {secret}"
            ),
        }
        for name, failure in failures.items():
            with (
                self.subTest(case=name),
                tempfile.TemporaryDirectory() as directory,
                patch.dict(
                    os.environ,
                    {"MAGPIE_ROUTER_DB": str(Path(directory) / "test.db")},
                ),
                patch(
                    "magpie_router.catalog.model_scope",
                    return_value=ModelScope((MODEL,), True),
                ),
                patch(
                    "magpie_router.catalog.checked_magpie",
                    return_value="2 exposed of 2",
                ),
                patch("magpie_router.catalog.run_magpie") as run,
            ):
                run.side_effect = [failure]
                self.assertEqual(sync_models(), (0, 1))
                stale = dict(offer_rows()[0])
                self.assertEqual(stale["status"], "stale")
                self.assertIn("spec_command", stale["error_code"])
                self.assertNotEqual(stale["error_code"], "spec_command")
                self.assertIn("[redacted]", stale["error_code"])
                self.assertNotIn(secret, stale["error_code"])
                if name == "nonzero_exit":
                    self.assertIn("exit 2", stale["error_code"])
                    self.assertIn("cli failed", stale["error_code"])
                    self.assertNotIn("C:\\certs", stale["error_code"])
                else:
                    self.assertIn("timed out", stale["error_code"])

    def test_initialize_replaces_legacy_single_table(self):
        """旧单表在初始化时移除，两张新表重建；其他历史表不受影响。"""
        with (
            tempfile.TemporaryDirectory() as directory,
            patch.dict(
                os.environ, {"MAGPIE_ROUTER_DB": str(Path(directory) / "legacy.db")}
            ),
        ):
            target = Path(directory) / "legacy.db"
            from magpie_router.store import initialize

            initialize()
            with closing(sqlite3.connect(target)) as connection:
                connection.execute("CREATE TABLE model_catalog (model_id TEXT)")
                connection.execute(
                    "INSERT INTO observations (taken_at, raw_text, completeness) "
                    "VALUES ('t','raw','partial')"
                )
                connection.commit()
            initialize()
            with closing(sqlite3.connect(target)) as connection:
                names = {
                    row[0]
                    for row in connection.execute(
                        "SELECT name FROM sqlite_master WHERE type='table'"
                    )
                }
                self.assertNotIn("model_catalog", names)
                self.assertIn("models", names)
                self.assertIn("provider_offers", names)
                self.assertEqual(
                    connection.execute("SELECT count(*) FROM observations").fetchone()[
                        0
                    ],
                    1,
                )


if __name__ == "__main__":
    unittest.main()
