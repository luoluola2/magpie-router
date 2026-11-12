"""采集、解析和查询当前可用模型的参数与报价。"""

from __future__ import annotations

import json
import re
import sqlite3
from dataclasses import dataclass
from datetime import datetime, timezone

from .magpie import MagpieError, checked_magpie, run_magpie
from .spec import load_spec, model_reference
from .store import catalog_completeness, connect, initialize

_FIELD_NAMES = ("context", "max output", "vision", "reasoning")
_MODEL_ROW = re.compile(r"^\s{2}([A-Za-z0-9][A-Za-z0-9_.-]*/[^\s]+)(?:\s{2,}|$)")
_PRICE = re.compile(r"\$([0-9]+(?:\.[0-9]+)?)/\$([0-9]+(?:\.[0-9]+)?) per 1M in/out")
_TIER = re.compile(
    r"over\s+([0-9]+(?:\.[0-9]+)?[kKmM]?) input tokens, the whole request:\s*"
    r"\$([0-9]+(?:\.[0-9]+)?)/\$([0-9]+(?:\.[0-9]+)?) in/out, cache\s+"
    r"\$([0-9]+(?:\.[0-9]+)?)/\$([0-9]+(?:\.[0-9]+)?)"
)


@dataclass(frozen=True)
class ModelRecord:
    """一次完整的模型规格和价格观测。"""

    model_id: str
    context: str
    max_output: str
    vision: str
    reasoning: str
    spec_sources: dict[str, str]
    input_price: str | None
    output_price: str | None
    cache_read_price: str | None
    cache_write_price: str | None
    cache_write_1h_price: str | None
    price_tiers: tuple[dict[str, str], ...]
    price_known: bool
    price_source: str
    billing_type: str
    price_kind: str


def parse_model_spec(model_id: str, output: str) -> tuple[dict[str, str], dict[str, str]]:
    """解析 CLI 的四项规格及每项来源，缺字段时拒绝记录。"""
    if not output.splitlines() or output.splitlines()[0].strip() != model_id:
        raise MagpieError(f"{model_id} 的规格标题不匹配。")
    fields: dict[str, str] = {}
    sources: dict[str, str] = {}
    for line in output.splitlines():
        match = re.match(r"^\s{2}(context|max output|vision|reasoning)\b\s+(.+?)\s*$", line)
        if not match:
            continue
        name, rest = match.groups()
        index = min(
            (position for marker in ("the vendor's list", "models.dev", "neither", "yours", "you set")
             if (position := rest.find(marker)) >= 0),
            default=-1,
        )
        if index <= 0:
            raise MagpieError(f"{model_id} 的 {name} 缺少值或来源。")
        if name in fields:
            raise MagpieError(f"{model_id} 的 {name} 重复。")
        fields[name] = rest[:index].strip()
        sources[name] = rest[index:].strip()
    missing = set(_FIELD_NAMES) - fields.keys()
    if missing:
        raise MagpieError(f"{model_id} 的规格输出缺少字段：{', '.join(sorted(missing))}。")
    for name in ("context", "max output"):
        if not re.fullmatch(r"(?:[1-9][0-9]*(?:\.[0-9]+)?[kKmM]?|unknown)", fields[name]):
            raise MagpieError(f"{model_id} 的 {name} 无法识别。")
    if fields["vision"] not in {"on", "off", "unknown"}:
        raise MagpieError(f"{model_id} 的 vision 无法识别。")
    return fields, sources


def parse_model_price(model_id: str, output: str) -> tuple[dict[str, str | None], tuple[dict[str, str], ...], bool, str]:
    """解析每百万 tokens 报价、缓存和输入长度阶梯。"""
    if not output.splitlines() or model_id not in output.splitlines()[0]:
        raise MagpieError(f"{model_id} 的价格标题不匹配。")
    if re.search(r"no price\s+is known", output):
        return {
            "input": None, "output": None, "cache_read": None,
            "cache_write": None, "cache_write_1h": None,
        }, (), False, "Magpie 回报无已知价格"
    base = _PRICE.search(output)
    if not base:
        raise MagpieError(f"{model_id} 的价格输出无法识别。")
    cache_read = cache_write = cache_write_1h = None
    cache = re.search(
        r"cache read\s+\$([0-9]+(?:\.[0-9]+)?),\s*cache write\s+\$([0-9]+(?:\.[0-9]+)?)"
        r"(?:\s*\([^)]*\))?(?:,\s*\$([0-9]+(?:\.[0-9]+)?)\s*\(1 hour\))?",
        output,
    )
    if not cache:
        raise MagpieError(f"{model_id} 的缓存报价无法识别。")
    cache_read, cache_write, cache_write_1h = cache.groups()
    tiers = tuple(
        {
            "threshold": threshold,
            "input": in_price,
            "output": out_price,
            "cache_read": cache_in,
            "cache_write": cache_out,
        }
        for threshold, in_price, out_price, cache_in, cache_out in _TIER.findall(output)
    )
    if len(tiers) != len(re.findall(r"over\s+\S+ input tokens", output)):
        raise MagpieError(f"{model_id} 的阶梯报价无法识别。")
    source_match = re.search(r"what (?:its provider lists|you said it costs|you set)([^\n]*)", output)
    source = source_match.group(0).split("· magpie model price", 1)[0].strip(" ·") if source_match else "Magpie model price CLI"
    return {
        "input": base.group(1), "output": base.group(2), "cache_read": cache_read,
        "cache_write": cache_write, "cache_write_1h": cache_write_1h,
    }, tiers, True, source


def _billing(model_id: str, price_known: bool) -> tuple[str, str]:
    """区分按量价、套餐额度和订阅参考价。"""
    provider = model_id.split("/", 1)[0]
    billing_type = {
        "codex": "subscription",
        "grok": "subscription",
        "opencode-go": "subscription_allowance",
        "workbuddy": "free_plan_credits",
        "app-yylx-io-10275": "metered_proxy",
        "deepseek": "metered_api",
        "openrouter": "upstream_usage",
        "opencode-zen-free": "free_channel",
        "our-free-model": "free_channel",
    }.get(provider, "provider_billing_unknown")
    if not price_known:
        return billing_type, "unknown"
    if billing_type in {"subscription", "subscription_allowance", "free_plan_credits"}:
        return billing_type, "reference"
    if billing_type == "free_channel":
        return billing_type, "channel_quote"
    return billing_type, "usage"


def parse_model_record(model_id: str, spec_output: str, price_output: str) -> ModelRecord:
    """合并一次规格和价格回读，不把未知报价当作零。"""
    fields, sources = parse_model_spec(model_id, spec_output)
    prices, tiers, known, source = parse_model_price(model_id, price_output)
    billing_type, price_kind = _billing(model_id, known)
    return ModelRecord(
        model_id, fields["context"], fields["max output"], fields["vision"],
        fields["reasoning"], sources, prices["input"], prices["output"],
        prices["cache_read"], prices["cache_write"], prices["cache_write_1h"],
        tiers, known, source, billing_type, price_kind,
    )


def model_scope() -> tuple[str, ...]:
    """合并路由候选与当前可直接选择的模型路径。"""
    spec = load_spec()
    references = {
        model_reference(reference)
        for group in spec.groups
        for reference in (
            *group.members,
            *(target for rule in group.rules for target in rule.targets),
        )
        if not reference.startswith("group/")
    }
    output = checked_magpie(["models"])
    selectable = {
        match.group(1)
        for line in output.splitlines()
        if (match := _MODEL_ROW.match(line)) and not match.group(1).startswith("group/")
    }
    if not selectable:
        raise MagpieError("无法从 magpie models 识别可选模型；未修改模型档案。")
    return tuple(sorted(references | {model_reference(ref) for ref in selectable}))


def _mark_stale(connection: sqlite3.Connection, model_id: str, attempted_at: str, billing_type: str, error_code: str) -> None:
    """保留上次成功数据，仅标记本次同步失败。"""
    connection.execute(
        """INSERT INTO model_catalog (
            model_id, billing_type, price_kind, last_attempt_at, status, error_code
        ) VALUES (?, ?, 'unknown', ?, 'stale', ?)
        ON CONFLICT(model_id) DO UPDATE SET
            last_attempt_at=excluded.last_attempt_at, status='stale', error_code=excluded.error_code""",
        (model_id, billing_type, attempted_at, error_code),
    )


def _save_record(connection: sqlite3.Connection, record: ModelRecord, fetched_at: str, completeness: str) -> None:
    """原子替换一条模型当前值。"""
    connection.execute(
        """INSERT INTO model_catalog (
            model_id, context, max_output, vision, reasoning, spec_sources_json,
            input_price, output_price, cache_read_price, cache_write_price, cache_write_1h_price,
            price_tiers_json, price_known, price_source, billing_type, price_kind,
            fetched_at, last_attempt_at, catalog_completeness, status, error_code
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'current', '')
        ON CONFLICT(model_id) DO UPDATE SET
            context=excluded.context, max_output=excluded.max_output, vision=excluded.vision,
            reasoning=excluded.reasoning, spec_sources_json=excluded.spec_sources_json,
            input_price=excluded.input_price, output_price=excluded.output_price,
            cache_read_price=excluded.cache_read_price, cache_write_price=excluded.cache_write_price,
            cache_write_1h_price=excluded.cache_write_1h_price, price_tiers_json=excluded.price_tiers_json,
            price_known=excluded.price_known, price_source=excluded.price_source,
            billing_type=excluded.billing_type, price_kind=excluded.price_kind,
            fetched_at=excluded.fetched_at, last_attempt_at=excluded.last_attempt_at,
            catalog_completeness=excluded.catalog_completeness, status='current', error_code=''""",
        (
            record.model_id, record.context, record.max_output, record.vision, record.reasoning,
            json.dumps(record.spec_sources, ensure_ascii=False), record.input_price, record.output_price,
            record.cache_read_price, record.cache_write_price, record.cache_write_1h_price,
            json.dumps(record.price_tiers, ensure_ascii=False), int(record.price_known), record.price_source,
            record.billing_type, record.price_kind, fetched_at, fetched_at, completeness,
        ),
    )


def sync_models() -> tuple[int, int]:
    """同步当前模型范围；失败时保留旧值并标 stale。"""
    models = model_scope()
    completeness = catalog_completeness(checked_magpie(["providers"]))
    attempted_at = datetime.now(timezone.utc).isoformat()
    records: list[ModelRecord] = []
    failed: list[tuple[str, str, str]] = []
    for model_id in models:
        phase = "spec_command"
        try:
            spec_result = run_magpie(["model", "spec", model_id])
            if spec_result.returncode:
                raise MagpieError("规格命令失败。")
            phase = "price_command"
            price_result = run_magpie(["model", "price", model_id])
            if price_result.returncode:
                raise MagpieError("价格命令失败。")
            phase = "parse"
            records.append(parse_model_record(model_id, spec_result.stdout, price_result.stdout))
        except MagpieError as error:
            diagnostic = str(error) if phase == "parse" else phase
            failed.append((model_id, _billing(model_id, False)[0], diagnostic))
    fetched_at = datetime.now(timezone.utc).isoformat()
    with connect(initialize()) as connection:
        for record in records:
            _save_record(connection, record, fetched_at, completeness)
        for model_id, billing_type, error_code in failed:
            _mark_stale(connection, model_id, attempted_at, billing_type, error_code)
        current = {row[0] for row in connection.execute("SELECT model_id FROM model_catalog")}
        connection.executemany(
            "DELETE FROM model_catalog WHERE model_id=?",
            [(model_id,) for model_id in current - set(models)],
        )
    return len(records), len(failed)


def model_rows() -> list[sqlite3.Row]:
    """返回按路径排序的当前模型档案。"""
    with connect(initialize()) as connection:
        return connection.execute("SELECT * FROM model_catalog ORDER BY model_id").fetchall()


def format_model_rows(rows: list[sqlite3.Row]) -> str:
    """格式化 CLI 表格，明确显示未知价格和过期值。"""
    lines = ["model | context | max output | vision | reasoning | in/out USD/M | cache read/write USD/M | billing | price kind | status"]
    for row in rows:
        price = (
            f"{row['input_price'] or '?'}/{row['output_price'] or '?'}"
            if row["price_known"] else "unknown"
        )
        cache = f"{row['cache_read_price'] or '?'}/{row['cache_write_price'] or '?'}"
        lines.append(
            f"{row['model_id']} | {row['context'] or 'unknown'} | {row['max_output'] or 'unknown'} | "
            f"{row['vision'] or 'unknown'} | {row['reasoning'] or 'unknown'} | {price} | {cache} | "
            f"{row['billing_type']} | {row['price_kind']} | {row['status']}"
        )
    return "\n".join(lines)
