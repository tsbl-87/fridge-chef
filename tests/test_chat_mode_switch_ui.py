"""模式切换与推荐加载态：静态契约（2026-12-22）。"""

from fastapi.testclient import TestClient

from app.main import app

client = TestClient(app)


def test_mode_switch_resets_chat_with_mode_guide_and_keeps_history_list() -> None:
    js = client.get("/static/chat.js").text
    for token in (
        "DIRECTION_GUIDES",
        "健身模式已开启",
        "普通模式已开启",
        "医疗健康模式已开启",
        "resetConversationForDirection",
        "showModeGuide",
        "已开启新的对话",
        "showEmptyNote(guide.title, guide.text)",
        "conversationTitleFromText",
        "activeConversationId = null",
        "renderConversations",
        "模式对话",
    ):
        assert token in js, token
    assert "/\\d\\s\\p{P}\\p{S}+/u" in js or "\\p{P}" in js


def test_suggestion_loading_keeps_old_chips_and_has_skeleton_timeout_fallback() -> None:
    js = client.get("/static/chat.js").text
    for token in (
        "SUGGESTION_SLOW_MS",
        "suggestionSlowTimer",
        "AbortController",
        "suggestionAbort",
        "FALLBACK_HOME_SUGGESTIONS",
        "FALLBACK_ROTATING_COPY",
        "prompt-skeleton",
        "prompt-refreshing",
        "建议加载较慢，先展示通用问法",
        "let suggestionState = \"loading\";",
        "renderMorePrompts",
        "morePromptsList",
    ):
        assert token in js, token
    html = client.get("/ui").text
    assert 'id="morePromptsList"' in html
    assert 'id="quickPrompts"' in html
    css = client.get("/static/chat.css").text
    for token in (".prompt-skeleton", ".prompt-refreshing", ".mode-status:empty", "@keyframes prompt-skeleton-pulse"):
        assert token in css, token
