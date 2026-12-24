"""Chat viewport layout contract: mode tabs initial/hidden, independent transcript scroll, bottom composer."""

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_chat_layout_css_contract() -> None:
    css = (ROOT / "app" / "static" / "chat.css").read_text(encoding="utf-8")
    for token in (
        "body.is-authenticated .chat-home.is-chatting > #messages",
        "body.is-authenticated .chat-home > :not(#messages)",
        "flex: 1 1 auto;",
        "flex: 0 0 auto;",
        "max-height: none;",
        "overflow-y: auto;",
        "position: sticky;",
        "bottom: 0;",
    ):
        assert token in css
    # Tabs are visible in the initial state; .is-chatting (set after the first user message) hides them.
    assert ".chat-home.is-chatting .mode-switch {" in css
    assert "display: none;" in css
    for selector in (
        ".chat-home.is-chatting .prompt-heading",
        ".chat-home.is-chatting .quick-prompts",
        ".chat-home.is-chatting .more-prompts",
    ):
        assert selector in css
    # 底部控件组（免责声明→输入框→语音快问/状态）贴屏；语音快问在输入框下方。
    assert "body.is-authenticated .chat-home > .chat-bottom {" in css
    assert "margin-top: auto;" in css
    assert "position: sticky;" in css
    assert "bottom: 0;" in css
    assert "background: var(--bg);" in css
    assert "body.is-authenticated .chat-home > .chat-bottom > .composer" in css
    assert "body.is-authenticated .chat-home > .chat-bottom > .chat-options" in css
    assert "body.is-authenticated {\n  height: 100dvh;\n  overflow: hidden;\n}" in css


def test_chat_layout_initial_state_hides_only_empty_transcript() -> None:
    js = (ROOT / "app" / "static" / "chat.js").read_text(encoding="utf-8")
    assert "if (!hasMessages) messagesBox.hidden = true;" in js
    # Initial home must not show the empty-note block; mode-switch remains visible until first message.
    assert 'showEmptyNote("还没开始聊"' not in js
    # Clear/new-chat/mode-switch guide still explicitly unhides its note.
    assert "messagesBox.hidden = false;" in js
