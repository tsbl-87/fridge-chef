"""AI token 用量账本与每用户日 / 月预算（持久化，跨进程共享）。

- 账本表 ai_usage_record：每次 LLM 调用后写一行（用户、场景、模型、token）。
- 预算按 UTC 自然日 / 自然月汇总 prompt + completion tokens；0 表示不限。
- 用量达到 80% 给出 warning（接口返回 + 日志），达到 100% 拒绝新的 AI 请求。
- 请求次数的分钟 / 日限流在 rate_limit.py；这里只负责 token 预算。
"""

from __future__ import annotations

import json
import logging
import math
import time
from collections.abc import Callable, Coroutine
from datetime import UTC, datetime, timedelta
from functools import partial, wraps
from typing import Any, ParamSpec, TypeVar, cast

import anyio
from fastapi import HTTPException
from sqlalchemy import delete, func, update
from sqlalchemy.exc import IntegrityError
from sqlmodel import Session, col, select

from app.config import settings
from app.models import AIQuotaLock, AIQuotaReservation, AIUsageRecord, utcnow
from app.services.metrics import extract_usage_tokens

logger = logging.getLogger(__name__)

BUDGET_WARNING_RATIO = 0.8


def _total_tokens(usage: dict[str, Any] | None) -> int:
    tokens = extract_usage_tokens(usage)
    return tokens["prompt_tokens"] + tokens["completion_tokens"]


def record_ai_usage(
    session: Session,
    *,
    user_id: int,
    operation: str,
    model: str = "unknown",
    usage: dict[str, Any] | None = None,
) -> AIUsageRecord | None:
    """把一次 LLM 调用的 usage 记入账本；没有 token 数据时什么也不做。"""
    tokens = extract_usage_tokens(usage)
    total = tokens["prompt_tokens"] + tokens["completion_tokens"]
    if total <= 0:
        return None
    record = AIUsageRecord(
        user_id=user_id,
        operation=operation,
        model=(model or "unknown")[:128],
        prompt_tokens=tokens["prompt_tokens"],
        completion_tokens=tokens["completion_tokens"],
        cached_prompt_tokens=tokens["cached_prompt_tokens"],
        total_tokens=total,
    )
    session.add(record)
    session.commit()
    return record


def record_ai_usage_isolated(
    engine: Any,
    *,
    user_id: int,
    operation: str,
    model: str = "unknown",
    usage: dict[str, Any] | None = None,
) -> AIUsageRecord | None:
    """在工作线程里用独立 Session 写账本（不把请求 Session 带过线程）。"""
    with Session(engine) as session:
        return record_ai_usage(
            session,
            user_id=user_id,
            operation=operation,
            model=model,
            usage=usage,
        )


async def record_ai_usage_async(
    engine: Any,
    *,
    user_id: int,
    operation: str,
    model: str = "unknown",
    usage: dict[str, Any] | None = None,
) -> None:
    """异步路由 / agent 循环里使用；记账失败只记日志，不打断主流程。"""
    if _total_tokens(usage) <= 0:
        return
    try:
        await anyio.to_thread.run_sync(
            partial(
                record_ai_usage_isolated,
                engine,
                user_id=user_id,
                operation=operation,
                model=model,
                usage=usage,
            )
        )
    except Exception:  # noqa: BLE001
        logger.exception("记录 AI token 用量失败（user=%s operation=%s）", user_id, operation)


def _as_utc(now: datetime | None) -> datetime:
    current = now or utcnow()
    if current.tzinfo is None:
        return current.replace(tzinfo=UTC)
    return current.astimezone(UTC)


def _next_day(day_start: datetime) -> datetime:
    return day_start + timedelta(days=1)


def _next_month(month_start: datetime) -> datetime:
    return (month_start.replace(day=28) + timedelta(days=4)).replace(
        day=1, hour=0, minute=0, second=0, microsecond=0
    )


def _sum_usage(session: Session, user_id: int, since: datetime) -> tuple[int, int]:
    """返回 (prompt_tokens, completion_tokens) 的区间合计。"""
    row = session.exec(
        select(
            func.coalesce(func.sum(AIUsageRecord.prompt_tokens), 0),
            func.coalesce(func.sum(AIUsageRecord.completion_tokens), 0),
        ).where(
            AIUsageRecord.user_id == user_id,
            AIUsageRecord.created_at >= since,
        )
    ).one()
    return int(row[0] or 0), int(row[1] or 0)


def estimate_cost_cny(prompt_tokens: int, completion_tokens: int) -> float:
    """按配置的 元/百万 token 单价粗估费用（四舍五入到 6 位小数；未配价则为 0）。"""
    return round(
        prompt_tokens / 1_000_000 * settings.ai_input_price_per_million_cny
        + completion_tokens / 1_000_000 * settings.ai_output_price_per_million_cny,
        6,
    )


def model_price_map() -> dict[str, dict[str, float]]:
    """解析 AI_MODEL_PRICES_JSON；格式非法时记 warning 并回落到全局单价。"""
    raw = (settings.ai_model_prices_json or "").strip()
    if not raw:
        return {}
    try:
        data = json.loads(raw)
    except (TypeError, ValueError):
        logger.warning("AI_MODEL_PRICES_JSON 不是合法 JSON，忽略按模型单价")
        return {}
    if not isinstance(data, dict):
        logger.warning("AI_MODEL_PRICES_JSON 应为 {model: {input, output}} 对象，忽略")
        return {}
    prices: dict[str, dict[str, float]] = {}
    for name, price in data.items():
        if not isinstance(price, dict):
            logger.warning("AI_MODEL_PRICES_JSON 的 %s 项不是对象，忽略", name)
            continue
        try:
            prices[str(name)] = {
                "input": max(0.0, float(price.get("input", 0) or 0)),
                "output": max(0.0, float(price.get("output", 0) or 0)),
            }
        except (TypeError, ValueError):
            logger.warning("AI_MODEL_PRICES_JSON 的 %s 项单价不是数字，忽略", name)
    return prices


def price_for_model(model: str | None) -> tuple[float, float]:
    """模型单价（元/百万 token）：命中的模型覆盖价，否则回落全局单价。"""
    override = model_price_map().get(model or "")
    if override is not None:
        return override["input"], override["output"]
    return (
        settings.ai_input_price_per_million_cny,
        settings.ai_output_price_per_million_cny,
    )


def model_cost_cny(model: str | None, prompt_tokens: int, completion_tokens: int) -> float:
    input_price, output_price = price_for_model(model)
    return round(
        prompt_tokens / 1_000_000 * input_price
        + completion_tokens / 1_000_000 * output_price,
        6,
    )


def _model_sums(
    session: Session, user_id: int, since: datetime
) -> list[dict[str, Any]]:
    """按模型汇总区间 token 与按模型单价估算的费用。"""
    rows = session.exec(
        select(
            AIUsageRecord.model,
            func.coalesce(func.sum(AIUsageRecord.prompt_tokens), 0),
            func.coalesce(func.sum(AIUsageRecord.completion_tokens), 0),
        )
        .where(
            AIUsageRecord.user_id == user_id,
            AIUsageRecord.created_at >= since,
        )
        .group_by(AIUsageRecord.model)
    ).all()
    result: list[dict[str, Any]] = []
    for row in rows:
        model = row[0] or "unknown"
        prompt = int(row[1] or 0)
        completion = int(row[2] or 0)
        input_price, output_price = price_for_model(model)
        result.append(
            {
                "model": model,
                "prompt_tokens": prompt,
                "completion_tokens": completion,
                "used_tokens": prompt + completion,
                "estimated_cost_cny": model_cost_cny(model, prompt, completion),
                "input_price_per_million_cny": input_price,
                "output_price_per_million_cny": output_price,
            }
        )
    result.sort(key=lambda item: (-item["used_tokens"], item["model"]))
    return result


def _period_status(
    used: int,
    limit: int,
    reset_at: datetime,
    *,
    prompt_tokens: int = 0,
    completion_tokens: int = 0,
    by_model: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    limited = limit > 0
    exceeded = limited and used >= limit
    warning = limited and used >= limit * BUDGET_WARNING_RATIO
    models = by_model or []
    cost = (
        round(sum(item["estimated_cost_cny"] for item in models), 6)
        if models
        else estimate_cost_cny(prompt_tokens, completion_tokens)
    )
    return {
        "used_tokens": used,
        "limit_tokens": limit,
        "remaining_tokens": max(0, limit - used) if limited else None,
        "percent_used": round(used / limit * 100, 2) if limited else None,
        "warning": warning,
        "exceeded": exceeded,
        "resets_at": reset_at.isoformat(),
        "prompt_tokens": prompt_tokens,
        "completion_tokens": completion_tokens,
        "estimated_cost_cny": cost,
        "by_model": models,
    }


def usage_summary(
    session: Session, user_id: int, *, now: datetime | None = None
) -> dict[str, Any]:
    """当前用户的日 / 月 token 用量、阈值、重置时间与可选费用估算（UTC）。"""
    current = _as_utc(now)
    day_start = current.replace(hour=0, minute=0, second=0, microsecond=0)
    month_start = day_start.replace(day=1)
    day_prompt, day_completion = _sum_usage(session, user_id, day_start)
    month_prompt, month_completion = _sum_usage(session, user_id, month_start)
    day_models = _model_sums(session, user_id, day_start)
    month_models = _model_sums(session, user_id, month_start)
    daily = _period_status(
        day_prompt + day_completion,
        settings.ai_daily_token_limit,
        _next_day(day_start),
        prompt_tokens=day_prompt,
        completion_tokens=day_completion,
        by_model=day_models,
    )
    monthly = _period_status(
        month_prompt + month_completion,
        settings.ai_monthly_token_limit,
        _next_month(month_start),
        prompt_tokens=month_prompt,
        completion_tokens=month_completion,
        by_model=month_models,
    )
    price_overrides = model_price_map()
    warnings: list[str] = []
    for label, status in (("今日", daily), ("本月", monthly)):
        if status["exceeded"]:
            warnings.append(f"{label} AI token 用量已达上限。")
        elif status["warning"]:
            warnings.append(f"{label} AI token 用量已超过 80%，请留意剩余额度。")
    pricing_configured = bool(
        settings.ai_input_price_per_million_cny
        or settings.ai_output_price_per_million_cny
        or price_overrides
    )
    pricing_unconfigured_note = ""
    if not pricing_configured:
        pricing_unconfigured_note = (
            "AI 成本单价尚未配置，估算费用按 0 显示；请部署者按合同设置 "
            "AI_INPUT_PRICE_PER_MILLION_CNY / AI_OUTPUT_PRICE_PER_MILLION_CNY 或 AI_MODEL_PRICES_JSON。"
        )
    return {
        "scope": "persistent",
        "generated_at": current.isoformat(),
        "daily": daily,
        "monthly": monthly,
        "warning": bool(warnings),
        "warnings": warnings,
        "pricing": {
            "currency": "CNY",
            "input_price_per_million_cny": settings.ai_input_price_per_million_cny,
            "output_price_per_million_cny": settings.ai_output_price_per_million_cny,
            "configured": pricing_configured,
            "unconfigured_warning": pricing_unconfigured_note,
            "models": [
                {
                    "model": model,
                    "input_price_per_million_cny": price["input"],
                    "output_price_per_million_cny": price["output"],
                }
                for model, price in sorted(price_overrides.items())
            ],
            "note": (
                "粗估：prompt_tokens（含缓存命中）按输入价计；按模型覆盖优先，"
                "未列出的模型回落全局单价；不是账单金额。"
            ),
        },
    }


def enforce_ai_token_budget(
    session: Session, user_id: int, *, now: datetime | None = None
) -> dict[str, Any]:
    """预算耗尽抛 429（带 Retry-After 到下一个 UTC 自然日 / 月）；未耗尽返回摘要。"""
    current = _as_utc(now)
    summary = usage_summary(session, user_id, now=current)
    daily = summary["daily"]
    monthly = summary["monthly"]
    if daily["exceeded"]:
        reset_at = datetime.fromisoformat(daily["resets_at"])
        raise HTTPException(
            status_code=429,
            detail=(
                f"今日 AI token 用量已达上限（{daily['used_tokens']}/{daily['limit_tokens']}），"
                "请明日再试或调整预算配置。"
            ),
            headers={
                "Retry-After": str(
                    max(1, math.ceil((reset_at - current).total_seconds()))
                )
            },
        )
    if monthly["exceeded"]:
        reset_at = datetime.fromisoformat(monthly["resets_at"])
        raise HTTPException(
            status_code=429,
            detail=(
                f"本月 AI token 用量已达上限（{monthly['used_tokens']}/{monthly['limit_tokens']}），"
                "请下月再试或调整预算配置。"
            ),
            headers={
                "Retry-After": str(
                    max(1, math.ceil((reset_at - current).total_seconds()))
                )
            },
        )
    if summary["warning"]:
        logger.warning(
            "AI token 预算告警 user=%s: %s", user_id, "；".join(summary["warnings"])
        )
    return summary


def _sum_reserved(
    session: Session, user_id: int, since: datetime, now: datetime
) -> int:
    value = session.exec(
        select(func.coalesce(func.sum(AIQuotaReservation.tokens), 0)).where(
            AIQuotaReservation.user_id == user_id,
            AIQuotaReservation.created_at >= since,
            AIQuotaReservation.expires_at > now,
        )
    ).one()
    return int(value or 0)


def _budget_exhausted_error(label: str, resets_at: str, now: datetime) -> HTTPException:
    reset_at = datetime.fromisoformat(resets_at)
    return HTTPException(
        status_code=429,
        detail=f"{label} AI token 额度已被进行中的请求预占，请稍后再试。",
        headers={"Retry-After": str(max(1, math.ceil((reset_at - now).total_seconds())))},
    )


def reserve_ai_token_budget(
    engine: Any, user_id: int, *, now: datetime | None = None, multiplier: int = 1
) -> dict[str, Any]:
    """原子地「检查预算 + 预留额度」：并发请求不会同时看见同一份剩余额度。

    通过每用户 `ai_quota_lock` 行的 UPDATE（SQLite 写锁 / PG 行锁）串行化；
    预留租约正常结束时由调用方释放，崩溃时由 TTL 过期自动失效。
    """
    current = _as_utc(now)
    requested = max(0, int(settings.ai_request_token_reserve)) * max(1, int(multiplier))
    if requested <= 0:
        with Session(engine) as session:
            return enforce_ai_token_budget(session, user_id, now=current)

    last_lock_error = False
    for _ in range(5):
        with Session(engine) as session:
            try:
                touched = session.execute(
                    update(AIQuotaLock)
                    .where(col(AIQuotaLock.user_id) == user_id)
                    .values(touched_at=current)
                )
                if getattr(touched, "rowcount", 0) == 0:
                    session.add(AIQuotaLock(user_id=user_id, touched_at=current))
                    try:
                        session.flush()
                    except IntegrityError:
                        # 另一个请求刚创建锁行；回滚后重试，下一轮会 UPDATE 到它。
                        session.rollback()
                        last_lock_error = True
                        time.sleep(0.01)
                        continue

                summary = enforce_ai_token_budget(session, user_id, now=current)
                session.exec(
                    delete(AIQuotaReservation).where(
                        col(AIQuotaReservation.user_id) == user_id,
                        col(AIQuotaReservation.expires_at) <= current,
                    )
                )
                session.flush()
                day_start = current.replace(hour=0, minute=0, second=0, microsecond=0)
                month_start = day_start.replace(day=1)
                reserved_day = _sum_reserved(session, user_id, day_start, current)
                reserved_month = _sum_reserved(session, user_id, month_start, current)
                daily = summary["daily"]
                monthly = summary["monthly"]
                limits: list[int] = [requested]
                if daily["limit_tokens"] > 0:
                    remaining_day = daily["limit_tokens"] - daily["used_tokens"] - reserved_day
                    if remaining_day <= 0:
                        raise _budget_exhausted_error("今日", daily["resets_at"], current)
                    limits.append(remaining_day)
                if monthly["limit_tokens"] > 0:
                    remaining_month = (
                        monthly["limit_tokens"] - monthly["used_tokens"] - reserved_month
                    )
                    if remaining_month <= 0:
                        raise _budget_exhausted_error("本月", monthly["resets_at"], current)
                    limits.append(remaining_month)
                tokens = min(limits)
                expires_at = current + timedelta(
                    seconds=max(1, int(settings.ai_reservation_ttl_seconds))
                )
                reservation = AIQuotaReservation(
                    user_id=user_id,
                    tokens=tokens,
                    created_at=current,
                    expires_at=expires_at,
                )
                session.add(reservation)
                session.commit()
                summary["reservation_id"] = reservation.id
                summary["reserved_tokens"] = tokens
                return summary
            except HTTPException:
                session.rollback()
                raise
            except IntegrityError:
                session.rollback()
                last_lock_error = True
                time.sleep(0.01)
    if last_lock_error:
        raise HTTPException(status_code=429, detail="AI 额度正在被其他请求占用，请稍后再试。")
    raise HTTPException(status_code=503, detail="AI 额度预留暂时不可用，请稍后再试。")


def release_ai_reservation(engine: Any, reservation_id: int | None) -> None:
    if not reservation_id:
        return
    with Session(engine) as session:
        session.exec(delete(AIQuotaReservation).where(col(AIQuotaReservation.id) == reservation_id))
        session.commit()


async def release_ai_reservation_async(engine: Any, reservation_id: int | None) -> None:
    """释放预留（在 finally 中调用；失败只记日志，租约仍会按 TTL 过期）。"""
    if not reservation_id:
        return
    try:
        await anyio.to_thread.run_sync(partial(release_ai_reservation, engine, reservation_id))
    except Exception:  # noqa: BLE001
        logger.exception("释放 AI token 预留失败 reservation=%s", reservation_id)


async def enforce_ai_quota(engine: Any, user_id: int, *, reserve_multiplier: int = 1) -> dict[str, Any]:
    """异步路由入口：请求次数限流 + 原子 token 预算检查与预留。"""
    from app.services.rate_limit import enforce_ai_limits_async

    await enforce_ai_limits_async(user_id)
    return await anyio.to_thread.run_sync(
        partial(reserve_ai_token_budget, engine, user_id, multiplier=reserve_multiplier)
    )


P = ParamSpec("P")
R = TypeVar("R")


def ai_quota_guard(
    func: Callable[P, Coroutine[Any, Any, R]],
) -> Callable[P, Coroutine[Any, Any, R]]:
    """给非流式异步端点加「原子预留 → 执行 → finally 释放」。

    端点必须通过关键字收到 current_user 与 session（FastAPI 与工具层都如此）。
    """

    @wraps(func)
    async def wrapped(*args: P.args, **kwargs: P.kwargs) -> R:
        values = cast(dict[str, Any], kwargs)
        current_user = values.get("current_user")
        session = values.get("session")
        if current_user is None or session is None:
            raise RuntimeError("ai_quota_guard 需要 current_user 与 session 关键字参数")
        # 短视频一次请求最多触发 5 次视觉模型调用，不能只按单次调用预留预算。
        reserve_multiplier = 5 if func.__name__ == "video_meal" else 1
        summary = await enforce_ai_quota(session.get_bind(), current_user.id or 0, reserve_multiplier=reserve_multiplier)
        reservation_id = summary.get("reservation_id") if isinstance(summary, dict) else None
        try:
            return await func(*args, **kwargs)
        finally:
            await release_ai_reservation_async(session.get_bind(), reservation_id)

    return wrapped
