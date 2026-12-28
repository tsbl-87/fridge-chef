"""T-171 WebSocket 语音对话：文本/音频 WAV 进 → 菜谱检索回答 → 客户端朗读文本。

鉴权：`/ws/voice?token=<access_token>`（短时 access token）。
不支持服务器 TTS；客户端收到 reply 后自行用 speechSynthesis 朗读。
"""

from __future__ import annotations

import base64
import binascii
import difflib
import json
import logging
import re
import tempfile
import time
from collections import deque
from fnmatch import fnmatch
from pathlib import Path
from urllib.parse import urlparse

import jwt
from fastapi import APIRouter, WebSocket, WebSocketDisconnect
from sqlalchemy import or_
from sqlmodel import Session, col, select
from starlette.concurrency import run_in_threadpool

from app.config import settings
from app.database import engine
from app.models import Recipe, RevokedToken, User
from app.security import decode_access_token
from app.services import local_speech
from app.services.auth_cookies import ACCESS_COOKIE
from app.services.recipe_rag import answer_recipe_question

router = APIRouter(tags=["voice-ws"])
logger = logging.getLogger(__name__)

MAX_AUDIO_BYTES = 5 * 1024 * 1024
VOICE_READ_STATE: dict[int, dict] = {}
VOICE_PENDING: dict[int, dict] = {}
VOICE_WS_ACTIVE: dict[int, int] = {}
MAX_WS_PER_USER = 4
MAX_WS_MESSAGES_PER_MINUTE = 30
MAX_WS_TEXT_CHARS = 800
_WS_STATE_TTL_SECONDS = 1800
_VOICE_KNOWN_PHRASES = (
    "我今天蛋白质吃够了吗",
    "我今天热量吃够了吗",
    "今天还能吃多少",
    "把今天的早餐读给我听",
    "把今天的午餐读给我听",
    "把今天的晚餐读给我听",
    "下一道",
    "重复一遍",
)


def _redis_ws_client():
    """仅在共享 Redis 限流启用时复用同一 Redis；其它后端退回进程内状态。"""
    if settings.rate_limit_backend != "redis":
        return None
    try:
        from app.services.rate_limit import get_redis_limiter

        return getattr(get_redis_limiter(), "_client", None)
    except Exception:  # noqa: BLE001
        logger.exception("WS 读取 Redis 客户端失败，本进程退回本地语音状态")
        return None


def _ws_acquire_slot(user_id: int) -> bool:
    client = _redis_ws_client()
    if client is not None:
        key = f"fridgechef:voice:active:{user_id}"
        try:
            count = int(client.incr(key))
            client.expire(key, _WS_STATE_TTL_SECONDS)
            if count > MAX_WS_PER_USER:
                client.decr(key)
                return False
            return True
        except Exception:  # noqa: BLE001
            logger.exception("WS Redis 连接计数失败，退回本地计数")
    if VOICE_WS_ACTIVE.get(user_id, 0) >= MAX_WS_PER_USER:
        return False
    VOICE_WS_ACTIVE[user_id] = VOICE_WS_ACTIVE.get(user_id, 0) + 1
    return True


def _ws_release_slot(user_id: int) -> None:
    client = _redis_ws_client()
    if client is not None:
        key = f"fridgechef:voice:active:{user_id}"
        try:
            remaining = int(client.decr(key))
            if remaining <= 0:
                client.delete(key)
            return
        except Exception:  # noqa: BLE001
            logger.exception("WS Redis 连接释放失败，退回本地计数")
    remaining = VOICE_WS_ACTIVE.get(user_id, 1) - 1
    if remaining > 0:
        VOICE_WS_ACTIVE[user_id] = remaining
    else:
        VOICE_WS_ACTIVE.pop(user_id, None)


def _get_ws_read_state(user_id: int) -> dict | None:
    client = _redis_ws_client()
    if client is not None:
        try:
            raw = client.get(f"fridgechef:voice:read:{user_id}")
            if raw:
                value = json.loads(raw)
                return value if isinstance(value, dict) else None
        except Exception:  # noqa: BLE001
            logger.exception("WS Redis 读取朗读状态失败")
    return VOICE_READ_STATE.get(user_id)


def _set_ws_read_state(user_id: int, state: dict) -> None:
    client = _redis_ws_client()
    if client is not None:
        try:
            client.setex(
                f"fridgechef:voice:read:{user_id}", _WS_STATE_TTL_SECONDS,
                json.dumps(state, ensure_ascii=False),
            )
        except Exception:  # noqa: BLE001
            logger.exception("WS Redis 保存朗读状态失败")
    VOICE_READ_STATE[user_id] = state


def _get_ws_pending(user_id: int) -> dict | None:
    client = _redis_ws_client()
    if client is not None:
        try:
            raw = client.get(f"fridgechef:voice:pending:{user_id}")
            if raw:
                value = json.loads(raw)
                return value if isinstance(value, dict) else None
        except Exception:  # noqa: BLE001
            logger.exception("WS Redis 读取待确认状态失败")
    return VOICE_PENDING.get(user_id)


def _set_ws_pending(user_id: int, value: dict) -> None:
    VOICE_PENDING[user_id] = value
    client = _redis_ws_client()
    if client is not None:
        try:
            client.setex(
                f"fridgechef:voice:pending:{user_id}", _WS_STATE_TTL_SECONDS,
                json.dumps(value, ensure_ascii=False),
            )
        except Exception:  # noqa: BLE001
            logger.exception("WS Redis 保存待确认状态失败")


def _clear_ws_pending(user_id: int) -> None:
    VOICE_PENDING.pop(user_id, None)
    client = _redis_ws_client()
    if client is not None:
        try:
            client.delete(f"fridgechef:voice:pending:{user_id}")
        except Exception:  # noqa: BLE001
            logger.exception("WS Redis 清除待确认状态失败")


def _origin_allowed(origin: str | None) -> bool:
    """兼容旧调用的主机名校验（不用于 Cookie 鉴权；Cookie 必须走完整同源校验）。"""
    if not origin:
        return True
    try:
        hostname = (urlparse(origin).hostname or "").strip("[]").lower()
    except ValueError:
        return False
    hosts = [item.strip().strip("[]").lower() for item in settings.trusted_hosts.split(",") if item.strip()]
    return bool(hostname) and any(fnmatch(hostname, allowed) for allowed in hosts)


def _origin_matches_host(origin: str | None, host: str | None) -> bool:
    """Cookie 鉴权只接受与当前 WebSocket Host 完全同源（scheme+host+port）的 Origin。"""
    if not origin or not host:
        return False
    try:
        parsed = urlparse(origin)
    except ValueError:
        return False
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        return False
    return parsed.netloc.lower() == str(host).strip().lower()


def _user_from_token(token: str) -> User | None:
    if not token:
        return None
    try:
        payload = decode_access_token(token)
        user_id = int(payload.get("sub", ""))
        jti = str(payload.get("jti") or "")
    except (jwt.InvalidTokenError, TypeError, ValueError):
        return None
    with Session(engine) as session:
        if not jti or session.get(RevokedToken, jti) is not None:
            return None
        user = session.get(User, user_id)
        if user is None or int(payload.get("ver", 0) or 0) != int(user.token_version or 0):
            return None
        return user


def _answer_for_user(question: str, user_id: int) -> dict:
    from app.services.health_diet import MEDICAL_REDLINE, guard_health_output, screen_health_question
    from app.services.voice_commands import read_request_meal_type

    def _guard_reply(reply: dict) -> dict:
        answer = str(reply.get("answer") or "")
        safe = guard_health_output(answer)
        if safe != answer:
            return {**reply, "answer": safe, "speak_text": safe, "mode": "medical-output-guard"}
        return reply

    screening = screen_health_question(question)
    if screening.get("blocked"):
        # 急症/用药红线必须先于菜谱 RAG、语音记餐与任何工具调用。
        return {
            "matched": True,
            "answer": MEDICAL_REDLINE,
            "speak_text": MEDICAL_REDLINE,
            "sources": [],
            "mode": "medical-redline",
        }

    with Session(engine) as session:
        pre_route = bool(
            read_request_meal_type(question)
            or any(
                word in question
                for word in (
                    "下一道", "下一个", "继续读", "重复一遍", "再说一遍", "再读一遍",
                    "吃够", "我今天蛋白", "我今天热量", "今天还能吃多少", "今日进度",
                    "吃了", "喝了", "今天蛋自质", "蛋白质吃够了吗",
                )
            )
        )
        if pre_route:
            command_reply = _voice_command_reply(question, user_id, session)
            if command_reply is not None:
                return _guard_reply(command_reply)
        recipes = list(
            session.exec(
                select(Recipe).where(
                    or_(col(Recipe.owner_id).is_(None), col(Recipe.owner_id) == user_id)
                )
            ).all()
        )
        recipe_reply = answer_recipe_question(question, recipes, top_k=3)
        if recipe_reply.get("matched"):
            return _guard_reply(recipe_reply)
        return _guard_reply(_voice_command_reply(question, user_id, session) or recipe_reply)


def _voice_reply(answer: str, **extra) -> dict:
    return {
        "matched": True,
        "answer": answer,
        "sources": [],
        "mode": "voice-command",
        **extra,
    }


def _voice_command_reply(question: str, user_id: int, session: Session) -> dict | None:
    """WS 语音问答优先走菜谱 RAG；没命中时处理口述记餐、进度、朗读脚本与近音确认。"""
    from app.services import agent as agent_service
    from app.services import voice_commands as vc

    text = (question or "").strip()
    if not text:
        return None
    user = session.get(User, user_id)
    if user is None:
        return None
    # 1) 待确认的近音意图
    pending = _get_ws_pending(user_id)
    if pending:
        if text in {"是的", "是", "对", "确认", "嗯", "好", "好的"}:
            _clear_ws_pending(user_id)
            confirmed = str(pending.get("text") or "")
            return _voice_command_reply(confirmed, user_id, session) or _voice_reply(f"已确认：{confirmed}")
        if any(word in text for word in ("不是", "不", "取消", "算了")):
            _clear_ws_pending(user_id)
            return _voice_reply("好的，已取消。请再说一遍或直接打字。")
        _clear_ws_pending(user_id)

    # 2) 朗读队列的「下一道 / 重复一遍」
    state = _get_ws_read_state(user_id)
    if any(word in text for word in ("下一道", "下一个", "继续读")):
        if not state or not state.get("items"):
            return _voice_reply("现在没有正在朗读的食谱；可以说「把今天的早餐读给我听」。")
        index = min(int(state.get("index", 0)) + 1, len(state["items"]) - 1)
        state["index"] = index
        _set_ws_read_state(user_id, state)
        item = state["items"][index]
        return _voice_reply(item, speak_text=item, read_position=f"{index + 1}/{len(state['items'])}", read_title=state.get("title", ""))
    if any(word in text for word in ("重复一遍", "再说一遍", "重复", "再读一遍")):
        if not state or not state.get("items"):
            return _voice_reply("现在没有正在朗读的内容；可以先说「把今天的早餐读给我听」。")
        index = min(int(state.get("index", 0)), len(state["items"]) - 1)
        item = state["items"][index]
        return _voice_reply(item, speak_text=item, read_position=f"{index + 1}/{len(state['items'])}", read_title=state.get("title", ""))

    # 3) 朗读今日某餐
    meal_type = vc.read_request_meal_type(text)
    if meal_type:
        script = vc.build_read_script(current_user=user, session=session, meal_type=meal_type)
        items = script.get("items") or []
        if not items:
            return _voice_reply(script["answer"])
        _set_ws_read_state(user_id, {
            "items": items, "index": 0, "title": script.get("title", ""), "source": script.get("source", ""),
        })
        answer = script["title"] + "：" + "\n".join(items) + "\n说「下一道」继续，说「重复一遍」再听一次。"
        return _voice_reply(answer, speak_text=items[0], read_position=f"1/{len(items)}", read_title=script["title"], read_items=items)

    # 4) 口述记一餐
    parsed = vc.parse_meal_text(text, session=session, user=user, source="voice")
    if parsed is not None:
        result = vc.log_parse_result(current_user=user, session=session, parsed=parsed)
        if result.get("matched"):
            return _voice_reply(result["answer"], mode="voice-meal", meal_logs=[_meal_brief(item) for item in result.get("logs", [])])
        return _voice_reply(result.get("answer") or "没有识别出可以记录的食物，请直接打字告诉我。")

    # 5) 热量 / 蛋白质进度
    answer = vc.parse_progress_question(text, current_user=user, session=session)
    if answer:
        return _voice_reply(answer)

    # 6) 近音容错：只有在明显像某个常见指令时才询问确认，不执行模糊猜测。
    normalized = re.sub(r"[\s，。？！,.?!]", "", text)
    best = ""
    best_ratio = 0.0
    for phrase in _VOICE_KNOWN_PHRASES:
        ratio = difflib.SequenceMatcher(None, normalized, phrase).ratio()
        if ratio > best_ratio:
            best, best_ratio = phrase, ratio
    if best_ratio >= 0.62:
        _set_ws_pending(user_id, {"text": best})
        return _voice_reply(
            f"我没太听清，你是不是想说「{best}」？说「是的」我就照这个做，说「不是」就取消；也可以直接打字。",
            voice_confirmation_required=True, candidate_intent=best,
        )
    # 7) 其余走本地规则兜底（月度 / 周度 / 慢病 / 替换等），不再外网搜时也返回文字
    fallback = agent_service.fallback_chat(
        text, current_user=user, session=session, allow_web=False, local_only=True
    )
    if isinstance(fallback, dict) and fallback.get("text"):
        return _voice_reply(str(fallback["text"]), mode="rule", recommendations=fallback.get("recommendations", []))
    return None


def _meal_brief(log: dict) -> dict:
    return {
        "id": log.get("id"),
        "dish_name": log.get("dish_name"),
        "meal_type": log.get("meal_type"),
        "calories_kcal": log.get("calories_kcal"),
        "protein_g": log.get("protein_g"),
    }


async def _transcribe_audio(audio_base64: str, mime_type: str = "audio/wav") -> str:
    if mime_type.lower() not in {"audio/wav", "audio/x-wav", "audio/wave"}:
        raise ValueError("只支持 WAV 录音")
    try:
        data = base64.b64decode(audio_base64.strip(), validate=True)
    except (binascii.Error, ValueError) as exc:
        raise ValueError("录音数据格式不对") from exc
    if len(data) < 44 or data[:4] != b"RIFF" or data[8:12] != b"WAVE":
        raise ValueError("只支持 WAV 录音")
    if len(data) > MAX_AUDIO_BYTES:
        raise ValueError("录音太长了，请说短一点")
    if not local_speech.available():
        raise RuntimeError("这台电脑没有可用的本地语音识别引擎")
    temporary = tempfile.NamedTemporaryFile(suffix=".wav", delete=False)
    path = Path(temporary.name)
    try:
        temporary.write(data)
        temporary.close()
        return await run_in_threadpool(local_speech.transcribe_wav, path)
    finally:
        try:
            path.unlink(missing_ok=True)
        except OSError:
            pass


@router.websocket("/ws/voice")
async def voice_ws(websocket: WebSocket) -> None:
    await websocket.accept()
    token = websocket.query_params.get("token", "")
    origin = websocket.headers.get("origin")
    host = websocket.headers.get("host")
    # 浏览器带 Origin 时必须与当前 Host 完全同源；非浏览器客户端通常不带 Origin（兼容测试/CLI）。
    token_origin_ok = not origin or _origin_matches_host(origin, host)
    user = _user_from_token(token) if token and token_origin_ok else None
    if user is None and not token and settings.auth_cookie_enabled:
        if _origin_matches_host(origin, host):
            user = _user_from_token(websocket.cookies.get(ACCESS_COOKIE, ""))
    if user is None:
        await websocket.send_json(
            {"type": "error", "code": "unauthorized", "message": "未登录或 token 无效"}
        )
        await websocket.close(code=4401)
        return
    user_id = user.id or 0
    if not _ws_acquire_slot(user_id):
        await websocket.send_json({"type": "error", "code": "too_many_connections", "message": "语音连接过多，请先关闭其他页面。"})
        await websocket.close(code=4429)
        return
    message_times: deque[float] = deque()
    try:
        while True:
            try:
                message = await websocket.receive_json()
            except ValueError:
                await websocket.send_json(
                    {"type": "error", "code": "bad_json", "message": "消息需要是 JSON 对象"}
                )
                continue
            if not isinstance(message, dict):
                await websocket.send_json({"type": "error", "message": "消息需要是 JSON 对象"})
                continue
            kind = message.get("type")
            if kind != "ping":
                now = time.monotonic()
                message_times.append(now)
                while message_times and now - message_times[0] > 60.0:
                    message_times.popleft()
                if len(message_times) > MAX_WS_MESSAGES_PER_MINUTE:
                    await websocket.send_json({"type": "error", "code": "rate_limited", "message": "语音请求太频繁了，请稍后再试。"})
                    continue
            if kind == "ping":
                await websocket.send_json({"type": "pong"})
                continue
            if kind == "text":
                text = str(message.get("text") or "").strip()
                if not text:
                    await websocket.send_json({"type": "error", "message": "请先输入问题"})
                    continue
                if len(text) > MAX_WS_TEXT_CHARS:
                    await websocket.send_json({"type": "error", "message": "这段话太长了，请缩短到 800 字以内。"})
                    continue
                await websocket.send_json({"type": "transcript", "text": text})
                reply = await run_in_threadpool(_answer_for_user, text, user_id)
                await websocket.send_json({"type": "reply", **reply})
                continue
            if kind == "audio":
                raw_audio = str(message.get("audio_base64") or "")
                if len(raw_audio) > (MAX_AUDIO_BYTES * 4 // 3 + 200):
                    await websocket.send_json({"type": "error", "message": "录音太长了，请说短一点"})
                    continue
                try:
                    transcript = await _transcribe_audio(
                        raw_audio,
                        str(message.get("mime_type") or "audio/wav"),
                    )
                except RuntimeError as exc:
                    await websocket.send_json(
                        {"type": "error", "code": "speech_unavailable", "message": str(exc)}
                    )
                    continue
                except ValueError as exc:
                    await websocket.send_json({"type": "error", "message": str(exc)})
                    continue
                await websocket.send_json({"type": "transcript", "text": transcript})
                reply = await run_in_threadpool(_answer_for_user, transcript, user_id)
                await websocket.send_json({"type": "reply", **reply})
                continue
            await websocket.send_json(
                {"type": "error", "message": "type 只支持 text / audio / ping"}
            )
    except WebSocketDisconnect:
        return
    finally:
        _ws_release_slot(user_id)
