"""采集、解析和查询模型规格与各供应商报价。"""

from __future__ import annotations

import json
import re
import sqlite3
from dataclasses import dataclass
from datetime import datetime, timezone

from .magpie import CommandResult, MagpieError, checked_magpie, run_magpie
from .spec import load_spec, model_reference
from .store import catalog_completeness, connect, initialize

_FIELD_NAMES = ("context", "max output", "vision", "reasoning")
_MODEL_ROW = re.compile(r"^\s{2}([A-Za-z0-9][A-Za-z0-9_.-]*/[^\s]+)(?:\s{2,}|$)")
_POSSIBLE_MODEL_ROW = re.compile(r"^\s{2}([A-Za-z0-9][A-Za-z0-9_.-]*/[^\s]+)")
_MODEL_LIST_FOOTER = re.compile(r"^https?://\S+/v1$")
_OFFER_TITLE = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.:@/-]*/[^\s]+")
_PRICE = re.compile(r"\$([0-9]+(?:\.[0-9]+)?)/\$([0-9]+(?:\.[0-9]+)?) per 1M in/out")
_TIER = re.compile(
    r"over\s+([0-9]+(?:\.[0-9]+)?[kKmM]?) input tokens, the whole request:\s*"
    r"\$([0-9]+(?:\.[0-9]+)?)/\$([0-9]+(?:\.[0-9]+)?) in/out, cache\s+"
    r"\$([0-9]+(?:\.[0-9]+)?)/\$([0-9]+(?:\.[0-9]+)?)"
)
_SIZE = re.compile(r"([0-9]+(?:\.[0-9]+)?)([kKmM]?)")
_SENSITIVE = re.compile(
    r"(?i)(sk-[A-Za-z0-9_-]+|NODE_EXTRA_CA_CERTS=\S+|"
    r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+|[A-Za-z]:\\[^\s]+|Bearer\s+\S+|"
    r"(?:api[_-]?key|token|secret|password)\s*[=:]\s*\S+)"
)

# 供应商路径到规范模型的显式映射；未登记的路径各自成为独立模型，不自动归并。
MODEL_ALIASES = {
    "app-yylx-io-10275/claude-opus-5-5": "claude-opus-5-5",
    "codex/gpt-6-astra": "gpt-6-astra",
    "codex/gpt-6-luna": "gpt-6-luna",
    "codex/gpt-6.1-sol": "gpt-6.1-sol",
    "codex/gpt-6.2-sol": "gpt-6.2-sol",
    "codex/gpt-6.2-astra": "gpt-6.2-astra",
    "codex/gpt-6.1-terra": "gpt-6.1-terra",
    "deepseek/deepseek-flash": "deepseek-v4.1-flash",
    "grok/grok-4.7": "grok-4.7",
    "grok/grok-4.7@500k": "grok-4.7",
    "opencode-go/hy4-flash-free": "hy4flash",
    "opencode-go/deepseek-v4.1-flash": "deepseek-v4.1-flash",
    "opencode-go/gemini-4-argon": "gemini-4-argon",
    "opencode-go/longcat-2.5-free": "longcat-2.5-free",
    "opencode-zen-free/deepseek-v4.1-flash-free": "deepseek-v4.1-flash",
    "opencode-zen-free/mimo-v2.6-flash-free": "mimo-v2.6-flash",
    "openrouter/cohere/north-mini-code:free": "north-mini-code",
    "openrouter/google/gemma-4-26b-a4b-it:free": "gemma-4-26b-a4b-it",
    "openrouter/nvidia/nemotron-3.5-lightning:free": "nemotron-3.5-lightning",
    "openrouter/nvidia/nemotron-3-ultra-550b-a55b:free": "nemotron-3-ultra-550b-a55b",
    "our-free-model/deepseek-v4.1-flash-free": "deepseek-v4.1-flash",
    "our-free-model/mimo-v2.6-flash-free": "mimo-v2.6-flash",
    "workbuddy/deepseek-v4.1-flash": "deepseek-v4.1-flash",
    "workbuddy/hy4free": "hy4",
    "workbuddy/hy4flash-free": "hy4flash",
    "workbuddy/kimi-k3.1-pro": "kimi-k3.1-pro",
    "opencode-go/qwen4-max": "qwen4-max",
    "trae-cn/deepseek-v4.1-flash-max": "deepseek-v4.1-flash",
}


@dataclass(frozen=True)
class OfferRecord:
    """一条供应商报价路径的规格与价格观测。"""

    offer_id: str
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


@dataclass(frozen=True)
class ModelScope:
    """本轮刷新范围及模型清单能否证明完整。"""

    offers: tuple[str, ...]
    complete: bool
    reason: str = ""


def model_id_for(offer_id: str) -> str:
    """返回报价路径对应的规范模型；未登记时保持路径本身。"""
    return MODEL_ALIASES.get(offer_id, offer_id)


def _redact(text: str) -> str:
    """压缩并脱敏外部诊断，避免把凭据或本机路径写入状态库。"""
    return _SENSITIVE.sub("[redacted]", " ".join(text.split()))[:200]


def _command_detail(result: CommandResult) -> str:
    """保留非零退出码和首行诊断，不复制完整原始输出。"""
    detail = result.stderr.strip() or result.stdout.strip()
    first = next(
        (line.strip() for line in detail.splitlines() if line.strip()), "无诊断输出"
    )
    return f"exit {result.returncode}: {_redact(first)}"


def parse_model_spec(
    offer_id: str, output: str
) -> tuple[dict[str, str], dict[str, str]]:
    """解析 CLI 的四项规格及每项来源，缺字段时拒绝记录。"""
    if not output.splitlines() or output.splitlines()[0].strip() != offer_id:
        raise MagpieError(f"{offer_id} 的规格标题不匹配。")
    fields: dict[str, str] = {}
    sources: dict[str, str] = {}
    for line in output.splitlines():
        match = re.match(
            r"^\s{2}(context|max output|vision|reasoning)\b\s+(.+?)\s*$", line
        )
        if not match:
            continue
        name, rest = match.groups()
        index = min(
            (
                position
                for marker in (
                    "the vendor's list",
                    "models.dev",
                    "neither",
                    "yours",
                    "you set",
                )
                if (position := rest.find(marker)) >= 0
            ),
            default=-1,
        )
        if index <= 0:
            raise MagpieError(f"{offer_id} 的 {name} 缺少值或来源。")
        if name in fields:
            raise MagpieError(f"{offer_id} 的 {name} 重复。")
        fields[name] = rest[:index].strip()
        sources[name] = rest[index:].strip()
    missing = set(_FIELD_NAMES) - fields.keys()
    if missing:
        raise MagpieError(
            f"{offer_id} 的规格输出缺少字段：{', '.join(sorted(missing))}。"
        )
    for name in ("context", "max output"):
        if not re.fullmatch(
            r"(?:[1-9][0-9]*(?:\.[0-9]+)?[kKmM]?|unknown)", fields[name]
        ):
            raise MagpieError(f"{offer_id} 的 {name} 无法识别。")
    if fields["vision"] not in {"on", "off", "unknown"}:
        raise MagpieError(f"{offer_id} 的 vision 无法识别。")
    return fields, sources


def _price_title_matches(offer_id: str, output: str) -> bool:
    """核对价格回读首行的完整路径，避免前缀相同的路径串用报价。"""
    lines = output.splitlines()
    if not lines:
        return False
    return any(
        _OFFER_TITLE.fullmatch(part.strip()) and part.strip() == offer_id
        for part in lines[0].split("·")
    )


def parse_model_price(
    offer_id: str, output: str
) -> tuple[dict[str, str | None], tuple[dict[str, str], ...], bool, str]:
    """解析每百万 tokens 报价、缓存和输入长度阶梯。"""
    if not _price_title_matches(offer_id, output):
        raise MagpieError(f"{offer_id} 的价格标题不匹配。")
    if re.search(r"no price\s+is known", output):
        return (
            {
                "input": None,
                "output": None,
                "cache_read": None,
                "cache_write": None,
                "cache_write_1h": None,
            },
            (),
            False,
            "Magpie 回报无已知价格",
        )
    base = _PRICE.search(output)
    if not base:
        raise MagpieError(f"{offer_id} 的价格输出无法识别。")
    cache = re.search(
        r"cache read\s+\$([0-9]+(?:\.[0-9]+)?),\s*cache write\s+\$([0-9]+(?:\.[0-9]+)?)"
        r"(?:\s*\([^)]*\))?(?:,\s*\$([0-9]+(?:\.[0-9]+)?)\s*\(1 hour\))?",
        output,
    )
    if not cache:
        raise MagpieError(f"{offer_id} 的缓存报价无法识别。")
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
        raise MagpieError(f"{offer_id} 的阶梯报价无法识别。")
    source_match = re.search(
        r"what (?:its provider lists|you said it costs|you set)([^\n]*)", output
    )
    source = (
        source_match.group(0).split("· magpie model price", 1)[0].strip(" ·")
        if source_match
        else "Magpie model price CLI"
    )
    return (
        {
            "input": base.group(1),
            "output": base.group(2),
            "cache_read": cache_read,
            "cache_write": cache_write,
            "cache_write_1h": cache_write_1h,
        },
        tiers,
        True,
        source,
    )


def _billing(offer_id: str, price_known: bool) -> tuple[str, str]:
    """区分按量价、套餐额度和订阅参考价。"""
    provider = offer_id.split("/", 1)[0]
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


def parse_offer_record(
    offer_id: str, spec_output: str, price_output: str
) -> OfferRecord:
    """合并一次规格和价格回读，不把未知报价当作零。"""
    fields, sources = parse_model_spec(offer_id, spec_output)
    prices, tiers, known, source = parse_model_price(offer_id, price_output)
    billing_type, price_kind = _billing(offer_id, known)
    return OfferRecord(
        offer_id,
        model_id_for(offer_id),
        fields["context"],
        fields["max output"],
        fields["vision"],
        fields["reasoning"],
        sources,
        prices["input"],
        prices["output"],
        prices["cache_read"],
        prices["cache_write"],
        prices["cache_write_1h"],
        tiers,
        known,
        source,
        billing_type,
        price_kind,
    )


def _models_output_issue(output: str) -> str:
    """检查模型清单首尾及每行格式；无法证明完整时返回原因。"""
    lines = output.rstrip().splitlines()
    if not lines or lines[0].strip() != "Routing groups":
        return "模型清单缺少开头"
    if not _MODEL_LIST_FOOTER.fullmatch(lines[-1].strip()):
        return "模型清单缺少结尾"
    if any(
        _POSSIBLE_MODEL_ROW.match(line) and not _MODEL_ROW.match(line) for line in lines
    ):
        return "模型清单包含无法解析的行"
    return ""


def model_scope() -> ModelScope:
    """合并路由候选与当前可直接选择的模型路径，并记录清单能否证明完整。"""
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
    issue = _models_output_issue(output)
    offers = tuple(sorted(references | {model_reference(ref) for ref in selectable}))
    return ModelScope(offers, not issue, issue)


def _size(value: str | None) -> int:
    """把 1M、500k 之类的容量换算成可比较的数字；未知记为 -1。"""
    tokens = _tokens(value)
    return -1 if tokens is None else tokens


def _tokens(value: str | None) -> int | None:
    """把容量文本换算为 token 数，未知值记 NULL，便于阈值查询与排序。"""
    match = _SIZE.fullmatch(value or "")
    if not match:
        return None
    return int(
        float(match.group(1))
        * {"": 1, "k": 1000, "m": 1_000_000}[match.group(2).lower()]
    )


def _known(value: str | None) -> int:
    """判断规格字段是否已知。"""
    return 0 if value in (None, "", "unknown") else 1


def _spec_rank(row: sqlite3.Row) -> tuple[int, int, int, int]:
    """先按已知字段数选择完整规格，再比较上下文、最大输出和视觉能力。"""
    known = sum(
        _known(row[field]) for field in ("context", "max_output", "vision", "reasoning")
    )
    return (
        known,
        _size(row["context"]),
        _size(row["max_output"]),
        {"on": 2, "off": 1}.get(row["vision"], 0),
    )


def _ensure_model(connection: sqlite3.Connection, model_id: str) -> None:
    """先建占位模型行，满足报价表的外键。"""
    connection.execute(
        """INSERT OR IGNORE INTO models (
            model_id, context, max_output, vision, reasoning, spec_sources_json
        ) VALUES (?, 'unknown', 'unknown', 'unknown', 'unknown', '{}')""",
        (model_id,),
    )


def _mark_stale(
    connection: sqlite3.Connection,
    offer_id: str,
    model_id: str,
    attempted_at: str,
    billing_type: str,
    error_code: str,
    completeness: str,
) -> None:
    """保留上次成功数据，仅标记本次同步未验证。"""
    _ensure_model(connection, model_id)
    connection.execute(
        """INSERT INTO provider_offers (
            offer_id, provider, model_id, billing_type, price_kind, last_attempt_at,
            catalog_completeness, status, error_code
        ) VALUES (?, ?, ?, ?, 'unknown', ?, ?, 'stale', ?)
        ON CONFLICT(offer_id) DO UPDATE SET
            last_attempt_at=excluded.last_attempt_at,
            catalog_completeness=excluded.catalog_completeness,
            status='stale', error_code=excluded.error_code""",
        (
            offer_id,
            offer_id.split("/", 1)[0],
            model_id,
            billing_type,
            attempted_at,
            completeness,
            error_code,
        ),
    )


def _mark_absent_stale(
    connection: sqlite3.Connection,
    offer_ids: list[str],
    attempted_at: str,
    completeness: str,
    reason: str,
) -> None:
    """目录不完整时保留缺席报价，明确标记未验证而不删除。"""
    connection.executemany(
        """UPDATE provider_offers SET last_attempt_at=?, catalog_completeness=?,
            status='stale', error_code=? WHERE offer_id=?""",
        [
            (attempted_at, completeness, f"scope_incomplete: {reason}", offer_id)
            for offer_id in offer_ids
        ],
    )


def _save_offer(
    connection: sqlite3.Connection,
    record: OfferRecord,
    fetched_at: str,
    completeness: str,
) -> None:
    """原子替换一条报价路径的当前值。"""
    _ensure_model(connection, record.model_id)
    connection.execute(
        """INSERT INTO provider_offers (
            offer_id, provider, model_id, context, max_output, context_tokens, max_output_tokens,
            vision, reasoning, spec_sources_json,
            input_price, output_price, cache_read_price, cache_write_price, cache_write_1h_price,
            price_tiers_json, price_known, price_source, billing_type, price_kind,
            fetched_at, last_attempt_at, catalog_completeness, status, error_code
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'current', '')
        ON CONFLICT(offer_id) DO UPDATE SET
            provider=excluded.provider, model_id=excluded.model_id,
            context=excluded.context, max_output=excluded.max_output,
            context_tokens=excluded.context_tokens, max_output_tokens=excluded.max_output_tokens,
            vision=excluded.vision,
            reasoning=excluded.reasoning, spec_sources_json=excluded.spec_sources_json,
            input_price=excluded.input_price, output_price=excluded.output_price,
            cache_read_price=excluded.cache_read_price, cache_write_price=excluded.cache_write_price,
            cache_write_1h_price=excluded.cache_write_1h_price, price_tiers_json=excluded.price_tiers_json,
            price_known=excluded.price_known, price_source=excluded.price_source,
            billing_type=excluded.billing_type, price_kind=excluded.price_kind,
            fetched_at=excluded.fetched_at, last_attempt_at=excluded.last_attempt_at,
            catalog_completeness=excluded.catalog_completeness, status='current', error_code=''""",
        (
            record.offer_id,
            record.offer_id.split("/", 1)[0],
            record.model_id,
            record.context,
            record.max_output,
            _tokens(record.context),
            _tokens(record.max_output),
            record.vision,
            record.reasoning,
            json.dumps(record.spec_sources, ensure_ascii=False),
            record.input_price,
            record.output_price,
            record.cache_read_price,
            record.cache_write_price,
            record.cache_write_1h_price,
            json.dumps(record.price_tiers, ensure_ascii=False),
            int(record.price_known),
            record.price_source,
            record.billing_type,
            record.price_kind,
            fetched_at,
            fetched_at,
            completeness,
        ),
    )


def _rebuild_models(connection: sqlite3.Connection) -> None:
    """按最完整规格重建模型表，并把供应商差异写成覆盖值。"""
    offers = connection.execute(
        "SELECT * FROM provider_offers ORDER BY offer_id"
    ).fetchall()
    best: dict[str, sqlite3.Row] = {}
    for offer in offers:
        if offer["context"] is None:
            continue
        current = best.get(offer["model_id"])
        if current is None or _spec_rank(offer) > _spec_rank(current):
            best[offer["model_id"]] = offer
    # 没有任何报价的模型行只可能来自身份归并的残留，不保留。
    connection.execute(
        "DELETE FROM models WHERE model_id NOT IN (SELECT DISTINCT model_id FROM provider_offers)"
    )
    for model_id in {offer["model_id"] for offer in offers}:
        chosen = best.get(model_id)
        if chosen is None:
            connection.execute(
                """UPDATE models SET context='unknown', max_output='unknown',
                    context_tokens=NULL, max_output_tokens=NULL,
                    vision='unknown', reasoning='unknown', spec_sources_json='{}',
                    fetched_at=NULL WHERE model_id=?""",
                (model_id,),
            )
            continue
        connection.execute(
            """UPDATE models SET context=?, max_output=?, context_tokens=?, max_output_tokens=?,
                vision=?, reasoning=?, spec_sources_json=?, fetched_at=? WHERE model_id=?""",
            (
                chosen["context"],
                chosen["max_output"],
                _tokens(chosen["context"]),
                _tokens(chosen["max_output"]),
                chosen["vision"],
                chosen["reasoning"],
                chosen["spec_sources_json"],
                chosen["fetched_at"],
                model_id,
            ),
        )
    # 旧行或未重新同步的报价补齐数值列，保证阈值查询不漏行。
    for offer in connection.execute(
        "SELECT offer_id, context, max_output FROM provider_offers WHERE context_tokens IS NULL"
    ).fetchall():
        connection.execute(
            "UPDATE provider_offers SET context_tokens=?, max_output_tokens=? WHERE offer_id=?",
            (
                _tokens(offer["context"]),
                _tokens(offer["max_output"]),
                offer["offer_id"],
            ),
        )
    for offer in offers:
        model = connection.execute(
            "SELECT context, max_output, vision, reasoning FROM models WHERE model_id=?",
            (offer["model_id"],),
        ).fetchone()
        connection.execute(
            """UPDATE provider_offers SET context_override=?, max_output_override=?,
                vision_override=?, reasoning_override=? WHERE offer_id=?""",
            (
                None
                if offer["context"] in (None, model["context"])
                else offer["context"],
                None
                if offer["max_output"] in (None, model["max_output"])
                else offer["max_output"],
                None if offer["vision"] in (None, model["vision"]) else offer["vision"],
                None
                if offer["reasoning"] in (None, model["reasoning"])
                else offer["reasoning"],
                offer["offer_id"],
            ),
        )


def sync_models() -> tuple[int, int]:
    """同步当前模型范围；失败或目录不完整时保留旧值并标 stale。"""
    scope = model_scope()
    completeness = catalog_completeness(checked_magpie(["providers"]))
    reasons = []
    if not scope.complete:
        reasons.append(scope.reason or "模型清单不完整")
    if completeness != "complete":
        reasons.append(f"供应商目录 {completeness}")
    can_prune = not reasons
    incomplete_reason = "；".join(reasons)
    attempted_at = datetime.now(timezone.utc).isoformat()
    records: list[OfferRecord] = []
    failed: list[tuple[str, str, str, str]] = []
    for offer_id in scope.offers:
        phase = "spec_command"
        try:
            spec_result = run_magpie(["model", "spec", offer_id])
            if spec_result.returncode:
                raise MagpieError(f"规格命令失败：{_command_detail(spec_result)}")
            phase = "price_command"
            price_result = run_magpie(["model", "price", offer_id])
            if price_result.returncode:
                raise MagpieError(f"价格命令失败：{_command_detail(price_result)}")
            phase = "parse"
            records.append(
                parse_offer_record(offer_id, spec_result.stdout, price_result.stdout)
            )
        except MagpieError as error:
            failed.append(
                (
                    offer_id,
                    model_id_for(offer_id),
                    _billing(offer_id, False)[0],
                    f"{phase}: {_redact(str(error))}",
                )
            )
    fetched_at = datetime.now(timezone.utc).isoformat()
    with connect(initialize()) as connection:
        for record in records:
            _save_offer(connection, record, fetched_at, completeness)
        for offer_id, model_id, billing_type, error_code in failed:
            _mark_stale(
                connection,
                offer_id,
                model_id,
                attempted_at,
                billing_type,
                error_code,
                completeness,
            )
        existing = {
            row[0] for row in connection.execute("SELECT offer_id FROM provider_offers")
        }
        absent = sorted(existing - set(scope.offers))
        if can_prune:
            connection.executemany(
                "DELETE FROM provider_offers WHERE offer_id=?",
                [(offer_id,) for offer_id in absent],
            )
        else:
            _mark_absent_stale(
                connection, absent, attempted_at, completeness, incomplete_reason
            )
        _rebuild_models(connection)
        stale = connection.execute(
            "SELECT COUNT(*) FROM provider_offers WHERE status='stale'"
        ).fetchone()[0]
    return len(records), stale


def model_rows() -> list[sqlite3.Row]:
    """返回按规范模型排序的模型表。"""
    with connect(initialize()) as connection:
        return connection.execute("SELECT * FROM models ORDER BY model_id").fetchall()


def offer_rows() -> list[sqlite3.Row]:
    """返回按报价路径排序的供应商表。"""
    with connect(initialize()) as connection:
        return connection.execute(
            "SELECT * FROM provider_offers ORDER BY offer_id"
        ).fetchall()


def format_catalog(models: list[sqlite3.Row], offers: list[sqlite3.Row]) -> str:
    """按模型分组输出规格和各供应商报价，明确显示未知价和过期值。"""
    grouped: dict[str, list[sqlite3.Row]] = {}
    for offer in offers:
        grouped.setdefault(offer["model_id"], []).append(offer)
    lines = ["model | context | max output | vision | reasoning"]
    for model in models:
        lines.append(
            f"{model['model_id']} | {model['context']} | {model['max_output']} | "
            f"{model['vision']} | {model['reasoning']}"
        )
        for offer in grouped.get(model["model_id"], []):
            price = (
                f"{offer['input_price'] or '?'}/{offer['output_price'] or '?'}"
                if offer["price_known"]
                else "unknown"
            )
            cache = f"{offer['cache_read_price'] or '?'}/{offer['cache_write_price'] or '?'}"
            overrides = " / ".join(
                value
                for value in (
                    offer["context_override"],
                    offer["max_output_override"],
                    offer["vision_override"],
                    offer["reasoning_override"],
                )
                if value
            )
            suffix = f" | override {overrides}" if overrides else ""
            lines.append(
                f"  {offer['offer_id']} | provider {offer['provider']} | {price} | cache {cache} | "
                f"{offer['billing_type']} | {offer['price_kind']} | {offer['status']}{suffix}"
            )
    return "\n".join(lines)
