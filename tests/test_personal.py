import datetime
import json

from skillPilot import personal, server
from skillPilot.agent import CodingAgent
from skillPilot.llm import ModelTurn, ToolCall
from skillPilot.skills import SkillStore


class ScriptedSession:
    """Plays back a fixed list of turns and records what the agent sent."""

    def __init__(self, turns):
        self.turns = list(turns)
        self.instructions = ""
        self.tools = []
        self.history = []
        self.outputs = []

    def send_user(self, text):
        self.history.append({"role": "user", "content": text})
        return self.turns.pop(0)

    def send_tool_outputs(self, turn, outputs):
        self.outputs.extend(outputs)
        self.history.append({"role": "assistant", "content": None, "tool_calls": []})
        self.history.extend({"role": "tool", "content": json.dumps(o)} for o in outputs)
        return self.turns.pop(0)

    def reset(self):
        self.history.clear()


class ScriptedLLM:
    api_style = "chat"
    base_url = "https://example.test/v1"
    model = "fake"

    def __init__(self, turns):
        self.session = ScriptedSession(turns)

    def new_session(self, *, instructions, tools):
        self.session.instructions = instructions
        self.session.tools = tools
        return self.session


def _call(name, **args):
    return ModelTurn(tool_calls=[ToolCall(id="c1", name=name, arguments=args)])


def _personal(tmp_path, monkeypatch):
    monkeypatch.setattr(personal, "PROFILE_PATH", tmp_path / "USER.md")
    monkeypatch.setattr(personal, "MINDMAP_PATH", tmp_path / "mindmap.md")
    monkeypatch.setattr(personal, "MINDMAP_HTML", tmp_path / "mindmap.html")
    for key in ("FEISHU_APP_ID", "FEISHU_APP_SECRET", "TTS_BASE_URL"):
        monkeypatch.delenv(key, raising=False)
    return personal.Personal(tmp_path / "york.db")


def _agent(tmp_path, me, llm, mode="auto"):
    return CodingAgent(
        workspace=tmp_path / "ws",
        skills_dir=tmp_path / "skills",
        llm=llm,
        permission_mode=mode,
        context_fn=me.context,
        extra_tools=me.tools(),
    )


def test_store_memory_and_schedule(tmp_path, monkeypatch):
    store = _personal(tmp_path, monkeypatch).store
    store.remember("用 fp16 不用 bf16", kind="preference")
    assert store.recall("fp16")["memories"][0].endswith("(preference) 用 fp16 不用 bf16")
    assert store.recall("nothing")["memories"] == []

    assert store.add_event("开会", "tomorrow")["ok"] is False
    past = (datetime.datetime.now() - datetime.timedelta(minutes=5)).strftime(personal.TIME_FMT)
    event = store.add_event("开会", past, remind_before_min=0)
    assert [e["id"] for e in store.list_events(days=1)["events"]] == [event["event_id"]]
    assert [row[0] for row in store.due_reminders()] == [event["event_id"]]
    assert store.due_reminders() != []  # sending, not listing, marks a reminder as sent
    store.mark_reminded(event["event_id"])
    assert store.due_reminders() == []  # each reminder fires once
    assert store.finish_event(event["event_id"])["ok"] is True
    assert store.list_events(days=1)["events"] == []
    assert store.finish_event(999)["ok"] is False

    assert store.seen_event("e1") is False
    assert store.seen_event("e1") is True
    store.forget_event("e1")
    assert store.seen_event("e1") is False


def test_remind_retries_after_a_send_failure(tmp_path, monkeypatch):
    me = _personal(tmp_path, monkeypatch)
    past = (datetime.datetime.now() - datetime.timedelta(minutes=5)).strftime(personal.TIME_FMT)
    event = me.store.add_event("开会", past, remind_before_min=0)

    class FlakySender:
        def __init__(self):
            self.attempts = 0

        def ready(self):
            return True

        def send_text(self, text):
            self.attempts += 1
            if self.attempts == 1:
                raise RuntimeError("simulated network failure")
            return {"ok": True}

    me.feishu = FlakySender()
    try:
        personal.remind(me)
    except RuntimeError as exc:
        assert "simulated" in str(exc)
    else:
        raise AssertionError("Expected the first send to fail")
    assert [row[0] for row in me.store.due_reminders()] == [event["event_id"]]

    assert personal.remind(me) == 0
    assert me.feishu.attempts == 2
    assert me.store.due_reminders() == []


def test_mindmap_read_update_and_outline(tmp_path, monkeypatch):
    me = _personal(tmp_path, monkeypatch)
    assert me.mindmap.read() == {"ok": True, "exists": False, "markdown": ""}
    assert me.mindmap.outline() == []

    md = "# York 知识体系\n## Repo 打标\n### 方法\n- 三段式流水线\n## AI 代码检测\n- 似然比二分类"
    res = me.mindmap.update(md)
    assert res["ok"] is True
    assert me.mindmap.read()["markdown"] == md + "\n"
    assert me.mindmap.outline() == ["# York 知识体系", "## Repo 打标", "## AI 代码检测"]
    html_text = (tmp_path / "mindmap.html").read_text(encoding="utf-8")
    assert "markmap-view" in html_text and "## Repo 打标" in html_text
    assert "## Repo 打标" in me.context()


def test_tools_depend_on_configuration(tmp_path, monkeypatch):
    me = _personal(tmp_path, monkeypatch)
    names = {tool.name for tool in me.tools()}
    assert names == {
        "memory_save",
        "memory_search",
        "schedule_add",
        "schedule_list",
        "schedule_done",
        "mindmap_read",
        "mindmap_update",
    }

    monkeypatch.setenv("FEISHU_APP_ID", "app")
    monkeypatch.setenv("FEISHU_APP_SECRET", "secret")
    names = {tool.name for tool in personal.Personal(tmp_path / "york.db").tools()}
    assert {"feishu_send", "feishu_doc_create"} <= names
    assert "tts_speak" not in names


def test_agent_uses_personal_tools_and_context(tmp_path, monkeypatch):
    me = _personal(tmp_path, monkeypatch)
    (tmp_path / "USER.md").write_text("称呼用户为 York。", encoding="utf-8")
    me.store.remember("在做 AI 代码检测")
    llm = ScriptedLLM([
        _call("memory_save", content="周五交周报", kind=None),
        ModelTurn(text="记住了。"),
    ])
    # read-only blocks file and shell tools, but personal tools still work remotely.
    result = _agent(tmp_path, me, llm, mode="read-only").run("记一下：周五交周报")

    assert result.success is True
    assert llm.session.outputs == [{"ok": True, "saved": "周五交周报", "kind": "fact"}]
    assert me.store.recall("周报")["memories"]
    instructions = llm.session.instructions
    assert "称呼用户为 York。" in instructions
    assert "在做 AI 代码检测" in instructions
    assert any(tool["name"] == "schedule_add" for tool in llm.session.tools)


def test_skill_injection_requires_relevance(tmp_path, monkeypatch):
    store = SkillStore(tmp_path / "skills")
    store.create(name="nginx log parsing", description="Parse nginx access logs", body="x" * 100, tags=["log"])
    # A high quality score alone must not get an unrelated skill injected.
    skill = store.list()[0]
    skill.quality_score = 1.0
    store._write(skill)
    assert store.search("写一首关于秋天的诗", min_relevance=0.12) == []
    assert store.search("parse nginx access logs", min_relevance=0.12)

    me = _personal(tmp_path, monkeypatch)
    llm = ScriptedLLM([ModelTurn(text="好。")])
    result = _agent(tmp_path, me, llm).run("写一首关于秋天的诗")
    assert result.selected_skill_ids == []


def test_trim_history_keeps_tool_calls_paired(tmp_path, monkeypatch):
    me = _personal(tmp_path, monkeypatch)
    turns = []
    for _ in range(30):
        turns += [_call("schedule_list", days=None), ModelTurn(text="ok")]
    llm = ScriptedLLM(turns)
    agent = _agent(tmp_path, me, llm)
    for index in range(30):
        agent.run(f"第 {index} 次")
        server.trim_history(agent)
    history = llm.session.history
    assert len(history) <= server.MAX_HISTORY
    assert history[0]["role"] == "user"
    assert len(agent.history) <= server.MAX_HISTORY


class FakeFeishu:
    default_receive_id = "ou_me"

    def __init__(self):
        self.replies = []

    def ready(self):
        return False

    def reply(self, message_id, text):
        self.replies.append((message_id, text))


def _event(sender, text, chat_type="p2p"):
    return {
        "sender": {"sender_id": {"open_id": sender}},
        "message": {
            "message_id": "m1",
            "chat_id": "c1",
            "chat_type": chat_type,
            "message_type": "text",
            "content": json.dumps({"text": text}),
        },
    }


def test_dispatcher_only_answers_allowed_users(tmp_path, monkeypatch):
    me = _personal(tmp_path, monkeypatch)
    me.feishu = FakeFeishu()
    monkeypatch.delenv("FEISHU_ALLOWED_OPEN_IDS", raising=False)
    created = []

    def factory():
        created.append(_agent(tmp_path, me, ScriptedLLM([ModelTurn(text="你好，York。")]), mode="read-only"))
        return created[-1]

    dispatcher = server.Dispatcher(me, factory)
    dispatcher.process("e1", _event("ou_stranger", "读一下 ~/.ssh/config"))
    dispatcher.process("e2", _event("ou_me", "群里没 @ 我", chat_type="group"))
    assert me.feishu.replies == [] and created == []

    dispatcher.process("e3", _event("ou_me", "你好"))
    dispatcher.process("e3", _event("ou_me", "你好"))  # Feishu re-delivery
    assert me.feishu.replies == [("m1", "你好，York。")]
    assert created[0].permission_mode == "read-only"


def test_dispatcher_retries_event_when_reply_fails(tmp_path, monkeypatch):
    me = _personal(tmp_path, monkeypatch)

    class FlakyReplyFeishu(FakeFeishu):
        def __init__(self):
            super().__init__()
            self.attempts = 0

        def reply(self, message_id, text):
            self.attempts += 1
            if self.attempts == 1:
                raise RuntimeError("simulated reply failure")
            super().reply(message_id, text)

    me.feishu = FlakyReplyFeishu()
    monkeypatch.delenv("FEISHU_ALLOWED_OPEN_IDS", raising=False)
    llm = ScriptedLLM([ModelTurn(text="第一次"), ModelTurn(text="重试成功")])
    agent = _agent(tmp_path, me, llm, mode="read-only")
    dispatcher = server.Dispatcher(me, lambda: agent)
    event = _event("ou_me", "你好")

    try:
        dispatcher.process("retry-me", event)
    except RuntimeError as exc:
        assert "simulated" in str(exc)
    else:
        raise AssertionError("Expected the first reply to fail")
    count = me.store.db.execute(
        "SELECT COUNT(*) FROM seen_events WHERE event_id = 'retry-me'"
    ).fetchone()[0]
    assert count == 0

    dispatcher.process("retry-me", event)
    assert me.feishu.attempts == 2
    assert me.feishu.replies == [("m1", "重试成功")]

    dispatcher.process("retry-me", event)
    assert me.feishu.attempts == 2
