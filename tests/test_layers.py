"""四层路由的结构约束。"""

import sqlite3
import tempfile
import unittest
from contextlib import closing
from dataclasses import replace
from pathlib import Path

from magpie_router.compare import diff_lines, topology_findings
from magpie_router.magpie import MagpieError
from magpie_router.model import Member, RouteGroup
from magpie_router.spec import DesiredSpec, application_order, load_spec, validate_spec
from magpie_router.store import _replace_current, initialize


class LayerTests(unittest.TestCase):
    """验证池复用、层级边界和手动资源隔离。"""

    def spec(self):
        """读取当前有效的四层规范。"""
        return load_spec()

    def test_shared_pool_and_order(self):
        """共享资源池合法且依赖先于调用方。"""
        spec = self.spec()
        validate_spec(spec)
        order = [group.id for group in application_order(spec)]
        self.assertLess(
            order.index("group/pool-build"), order.index("group/task-implement")
        )
        self.assertEqual(order[-1], "group/entry-work")

    def test_v4_native_classifier_and_strong_boundary(self):
        """强化链可自动命中并显式降级，但强化池不可混入普通兜底。"""
        spec = load_spec()
        validate_spec(spec)
        self.assertEqual(application_order(spec)[-1].id, "group/entry-work")
        strong_id = "group/task-implement-strong"
        altered = tuple(
            replace(group, members=("group/pool-build-strong", "group/pool-fallback"))
            if group.id == strong_id
            else group
            for group in spec.groups
        )
        with self.assertRaises(MagpieError):
            validate_spec(DesiredSpec("v4", altered))
        altered = tuple(
            replace(
                group,
                members=tuple(
                    member for member in group.members if member != strong_id
                ),
            )
            if group.id == "group/entry-work"
            else group
            for group in spec.groups
        )
        with self.assertRaises(MagpieError):
            validate_spec(DesiredSpec("v4", altered))
        altered = tuple(
            replace(group, rules=()) if group.id == "group/entry-work" else group
            for group in spec.groups
        )
        with self.assertRaises(MagpieError):
            validate_spec(DesiredSpec("v4", altered))

    def test_v4_target_work_intents_and_dependencies(self):
        """Work 自动命中强化，任务层使用 when= 表达式但不使用长度分流。"""
        spec = load_spec()
        work = next(group for group in spec.groups if group.id == "group/entry-work")
        self.assertIn("group/task-implement-strong", work.members)
        strong_rules = [
            rule for rule in work.rules if "group/task-implement-strong" in rule.targets
        ]
        self.assertEqual(len(strong_rules), 2)
        self.assertFalse(
            any(
                "tokens" in dict(rule.conditions)
                for group in spec.groups
                for rule in group.rules
            )
        )
        self.assertTrue(
            any(
                rule.expressions
                for group in spec.groups
                if group.layer == "task"
                for rule in group.rules
            )
        )
        self.assertNotIn("group/task-sota", work.members)

    def test_v4_reserve_pool_merged_into_build_and_retired(self):
        """实现后备并入主力池并登记退役；WorkBuddy 排在 OpenCode Go 之前。"""
        spec = load_spec()
        groups = {group.id: group for group in spec.groups}
        self.assertNotIn("group/pool-build-reserve", groups)
        self.assertEqual(
            groups["group/pool-build"].members,
            (
                "codex/gpt-6.1-terra",
                "grok/grok-4.7@500k:xhigh",
                "group/model-deepseek-max",
                "group/model-hy4-flash-free",
            ),
        )
        self.assertEqual(
            groups["group/task-implement"].members,
            ("group/pool-build", "group/pool-fallback", "group/pool-emergency"),
        )
        actual = [
            RouteGroup(
                "pool-build-reserve",
                "Reserve",
                (Member("workbuddy/deepseek-v4.1-flash:max", True, ""),),
                "order",
                "turn",
            )
        ]
        self.assertIn("RETIRED group/pool-build-reserve", diff_lines(actual, spec))

    def test_retired_and_unknown_groups_remain_distinct(self):
        """已知退役组阻止完整匹配，未知组只报告且不能推断应删除。"""
        spec = load_spec()
        actual = [
            RouteGroup(
                "task-long",
                "Long",
                (Member("group/pool-long", True, ""),),
                "order",
                "turn",
            ),
            RouteGroup(
                "personal",
                "Personal",
                (Member("vendor/model", True, ""),),
                "order",
                "turn",
            ),
        ]
        lines = diff_lines(actual, spec)
        self.assertIn("RETIRED group/task-long", lines)
        self.assertIn("UNKNOWN group/personal", lines)
        findings = topology_findings(actual)
        self.assertTrue(
            any(
                item.group == "group/task-long" and item.severity == "error"
                for item in findings
            )
        )
        self.assertTrue(
            any(
                item.group == "group/personal" and item.severity == "warning"
                for item in findings
            )
        )

    def test_forbidden_references(self):
        """跨层、同层、缺失兜底和手动模型不能进入自动链。"""
        spec = self.spec()
        for group_id, changes in (
            (
                "group/task-general",
                {
                    "members": (
                        "vendor/model",
                        "group/pool-fallback",
                        "group/pool-emergency",
                    )
                },
            ),
            ("group/task-general", {"members": ("group/pool-general",)}),
            (
                "group/task-general",
                {"members": ("group/pool-general", "group/pool-fallback")},
            ),
            ("group/pool-general", {"members": ("group/pool-fallback",)}),
            ("group/pool-general", {"members": ("vendor/opus",)}),
            (
                "group/task-general",
                {
                    "members": (
                        "group/pool-sota",
                        "group/pool-fallback",
                        "group/pool-emergency",
                    )
                },
            ),
            ("group/entry-work", {"members": ("group/task-sota",)}),
            (
                "group/model-deepseek-max",
                {"members": ("group/model-deepseek-low",)},
            ),
            ("group/task-general", {"classifier": "codex/gpt-6.2-sol"}),
        ):
            groups = tuple(
                replace(group, **changes) if group.id == group_id else group
                for group in spec.groups
            )
            with (
                self.subTest(group_id=group_id, changes=changes),
                self.assertRaises(MagpieError),
            ):
                validate_spec(DesiredSpec("v4", groups))

    def test_unreferenced_model_group_rejected(self):
        """没有资源池引用的模型聚合属于规范错误。"""
        spec = self.spec()
        groups = tuple(
            replace(group, members=("group/model-deepseek-max",))
            if group.layer == "pool" and "group/model-hy4-flash-free" in group.members
            else group
            for group in spec.groups
        )
        with self.assertRaises(MagpieError):
            validate_spec(DesiredSpec("v4", groups))

    def test_task_layer_may_reference_same_layer_task(self):
        """任务层可以引用同层任务，但不能跳过资源池直接调度。"""
        spec = self.spec()
        groups = tuple(
            replace(
                group,
                members=(
                    "group/task-review",
                    "group/pool-general",
                    "group/pool-reason",
                    "group/pool-fallback",
                    "group/pool-emergency",
                ),
            )
            if group.id == "group/task-general"
            else group
            for group in spec.groups
        )
        validate_spec(DesiredSpec("v4", groups))

    def test_observed_layer_defaults_to_unknown(self):
        """镜像只标记已知规范 ID，不臆测未识别组的层级。"""
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "router.db"
            initialize(path)
            actual = RouteGroup(
                "other", "Other", (Member("vendor/model", True, ""),), "order", "turn"
            )
            with closing(sqlite3.connect(path)) as connection:
                _replace_current(connection, [actual], {"group/known": "pool"})
                self.assertEqual(
                    connection.execute("SELECT layer FROM groups").fetchone()[0],
                    "unknown",
                )

    def test_live_topology_checks_members_rules_and_classifier(self):
        """实时任务直连模型、资源池引用组和规则跨层均必须报告。"""
        with tempfile.TemporaryDirectory():
            from magpie_router.spec import default_spec_path

            groups = [
                RouteGroup(
                    "task-general",
                    "General",
                    (Member("vendor/model", True, ""),),
                    "order",
                    "turn",
                ),
                RouteGroup(
                    "pool-reason",
                    "Reason",
                    (Member("group/pool-fallback", True, ""),),
                    "smart",
                    "auto",
                ),
                RouteGroup(
                    "entry-work",
                    "Work",
                    (Member("group/task-general", True, ""),),
                    "order",
                    "turn",
                    (),
                    "group/pool-classify",
                ),
            ]
            findings = [
                finding
                for finding in topology_findings(groups, default_spec_path())
                if finding.group
                in {
                    "group/task-general",
                    "group/pool-reason",
                    "group/entry-work",
                }
            ]
            messages = [finding.message for finding in findings]
            self.assertEqual(len(findings), 3)
            self.assertTrue(all(finding.severity == "error" for finding in findings))
            self.assertTrue(any("vendor/model" in message for message in messages))
            self.assertTrue(
                any("group/pool-classify" in message for message in messages)
            )
