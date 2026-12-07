"""Feishu bot entry: chat with the personal agent from Feishu over a long connection (lark-oapi).

Remote sessions always run read-only: no file writes and no shell commands, only reads and the
personal tools (memory, schedule, Feishu). Only open_ids in FEISHU_ALLOWED_OPEN_IDS (or, if empty,
FEISHU_DEFAULT_RECEIVE_ID) can talk to it. The SDK callback only enqueues; one worker thread runs
the agent, so the sqlite store is never used concurrently.
"""

from __future__ import annotations

import json
import os
import queue
import threading
from typing import Any, Callable

from .agent import CodingAgent

# ── 配置区 ──
MAX_HISTORY = 40        # 每个会话保留的消息条数，挂久了不至于无限膨胀
QUEUE_SIZE = 64
RESET_WORDS = {"new", "重置", "清空"}


def message_text(message: dict[str, Any]) -> str:
    """Plain text of a message, without the `@_user_1` placeholders left by @-mentions."""
    if message.get("message_type") != "text":
        return ""
    try:
        text = json.loads(message.get("content") or "{}").get("text", "")
    except ValueError:
        return ""
    for mention in message.get("mentions") or []:
        text = text.replace(mention.get("key", ""), " ")
    return text.strip()


def trim_history(agent: CodingAgent) -> None:
    """Keep about MAX_HISTORY messages, cutting at a user turn so tool calls stay paired."""
    del agent.history[:-MAX_HISTORY]
    session = agent._session
    if session is None or len(session.history) <= MAX_HISTORY:
        return
    starts = [i for i, item in enumerate(session.history) if item.get("role") == "user"]
    cut = next((i for i in starts if len(session.history) - i <= MAX_HISTORY), starts[-1])
    del session.history[:cut]


class Dispatcher:
    def __init__(self, personal: Any, agent_factory: Callable[[], CodingAgent]) -> None:
        self.store = personal.store
        self.feishu = personal.feishu
        self.agent_factory = agent_factory
        allowed = [item.strip() for item in os.getenv("FEISHU_ALLOWED_OPEN_IDS", "").split(",") if item.strip()]
        self.allowed = set(allowed or ([self.feishu.default_receive_id] if self.feishu.default_receive_id else []))
        self.agents: dict[str, CodingAgent] = {}
        self.jobs: queue.Queue = queue.Queue(maxsize=QUEUE_SIZE)
        threading.Thread(target=self._worker, daemon=True).start()

    def submit(self, event_id: str, event: dict[str, Any]) -> None:
        try:
            self.jobs.put_nowait((event_id, event))
        except queue.Full:
            print("[york] queue full, dropped event " + event_id, flush=True)

    def _worker(self) -> None:
        while True:
            event_id, event = self.jobs.get()
            try:
                self.process(event_id, event)
            except Exception as exc:  # one bad message must not take the service down
                print(f"[york] event failed: {type(exc).__name__}: {exc}", flush=True)
            finally:
                self.jobs.task_done()

    def process(self, event_id: str, event: dict[str, Any]) -> None:
        if event_id and self.store.seen_event(event_id):
            return
        try:
            self._process(event)
        except Exception:
            if event_id:
                self.store.forget_event(event_id)
            raise

    def _process(self, event: dict[str, Any]) -> None:
        message = event.get("message") or {}
        message_id = message.get("message_id", "")
        sender = ((event.get("sender") or {}).get("sender_id") or {}).get("open_id", "")
        chat_id = message.get("chat_id", "")
        text = message_text(message)
        print(f"[york] {chat_id} | {sender} | {message.get('message_type')} | {text[:80]}", flush=True)
        if message.get("chat_type") == "group" and not message.get("mentions"):
            return  # in groups only answer when @-mentioned
        if sender not in self.allowed:
            # Stay silent so strangers cannot use the bot as a relay. Put the open_id printed
            # above into FEISHU_ALLOWED_OPEN_IDS to allow it.
            print("[york] open_id not in FEISHU_ALLOWED_OPEN_IDS, ignored", flush=True)
            return
        if not message_id:
            return
        if not text:
            self.feishu.reply(message_id, "目前只认文本消息。")
            return
        agent = self.agents.get(chat_id)
        if agent is None:
            agent = self.agents[chat_id] = self.agent_factory()
        if text in RESET_WORDS:
            agent.clear_session()
            self.feishu.reply(message_id, "已清空上下文。")
            return
        result = agent.run(text)
        trim_history(agent)
        self.feishu.reply(message_id, result.final)


def serve_ws(personal: Any, agent_factory: Callable[[], CodingAgent]) -> int:
    try:
        import lark_oapi as lark
    except ImportError:
        print("[york] long-connection mode needs the Feishu SDK: pip install lark-oapi")
        return 1
    if not personal.feishu.ready():
        print("[york] FEISHU_APP_ID / FEISHU_APP_SECRET are not set; cannot connect.")
        return 1
    dispatcher = Dispatcher(personal, agent_factory)
    if not dispatcher.allowed:
        print("[york] FEISHU_ALLOWED_OPEN_IDS and FEISHU_DEFAULT_RECEIVE_ID are both empty, so every "
              "message is ignored. Message the bot once and copy the open_id from the log.")

    def on_message(data: Any) -> None:
        body = json.loads(lark.JSON.marshal(data))
        dispatcher.submit((body.get("header") or {}).get("event_id", ""), body.get("event") or {})

    handler = lark.EventDispatcherHandler.builder("", "").register_p2_im_message_receive_v1(on_message).build()
    client = lark.ws.Client(
        personal.feishu.app_id,
        personal.feishu.app_secret,
        event_handler=handler,
        log_level=lark.LogLevel.INFO,
    )
    print("[york] long connection starting (event subscription must be set to long connection)", flush=True)
    try:
        client.start()
    except KeyboardInterrupt:
        print()
    return 0
