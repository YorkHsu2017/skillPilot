"""Personal-assistant layer on top of CodingAgent: long-term memory, schedule, mindmap, Feishu, TTS.

Ported from ~/.yh/york using only the standard library.

    york                 interactive chat (local terminal, mutating tools ask first)
    york ask "..."       one question
    york remind          send due reminders to Feishu (run from cron)
    york report          draft today's daily report and send it to Feishu (run from cron)
    york map [days]      update the Markdown knowledge mindmap from recent work (default 7 days)
    york serve           Feishu bot via long connection (remote sessions are read-only)
"""

from __future__ import annotations

import datetime
import html
import json
import os
import sqlite3
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

from .agent import CodingAgent, _truncate
from .cli import Console, _load_env_file, _repl
from .llm import OpenAICompatibleLLM
from .tools import ToolSpec, WorkspaceTools, _object_schema

# ── 配置区 ──
HOME = Path("~/.skillPilot").expanduser()
ENV_FILE = HOME / ".env"              # 模型、飞书、TTS 的配置和密钥
DB_PATH = HOME / "york.db"            # 记忆 + 日程（表结构与 ~/.yh/york 一致）
SKILLS_DIR = HOME / "skills"          # 跨仓库共享的 skill 库
PROFILE_PATH = HOME / "USER.md"       # 用户画像，存在就整段进 system prompt
MINDMAP_PATH = HOME / "mindmap.md"    # Markdown 树状个人知识体系
MINDMAP_HTML = HOME / "mindmap.html"  # 交互式 Markmap 思维导图（单文件 HTML）
AUDIO_DIR = HOME / "audio"
WORKSPACE = Path.home()               # agent 的工作目录；文件工具不能越出这里
LOCAL_MODE = "ask"                    # 本地终端：写文件 / 跑命令前先问
MAX_STEPS = 30
MAX_OUTPUT_TOKENS = 32768
REQUEST_TIMEOUT = 1200
RECENT_MEMORIES = 5
TTS_LANG = "zh"
REPORT_DIRS = [Path.home() / name for name in ("work", "scripts", "benchmark", ".yh")]
REPORT_MAX_FILES = 200
REPORT_PROMPT = """根据下面列出的今天改动过的文件，起草一份中文工作日报。需要细节就用 read_file / grep 去看文件内容。
要求：
1. 突出核心方法和结论：方法一两句话说清为什么这么设计，结论用具体数字说话。
2. 不出现具体文件名（脚本、报告、数据文件名都不写），用一句话描述代替；模型名、方法名可以说。
3. 使用简短直接的表达，以事实和数字说明进展与局限；避免套话、冗长排版和 emoji。
只输出日报正文。

今天改动过的文件（相对 {workspace}）：
{files}"""

MINDMAP_PROMPT = """根据最近 {days} 天改动过的文件，更新用户的个人知识体系思维导图。
请先调用 mindmap_read 查看当前导图（如果存在），再用 read_file / grep 了解最近新增或推进的工作，最后调用 mindmap_update 保存更新后的完整 Markdown 思维导图。

Markdown 思维导图格式要求：
1. 用 `#` 作为根节点（如 `# 个人知识体系`），`##` 作为一级课题分支（如项目/研究方向），`###` 或缩进列表 `- ` 作为子分支（核心方法、关键实验结论与数字、关键路径/入口、待解决卡点）。
2. 保留已有导图中仍然有效的历史课题和结论，把最近 {days} 天的新进展归类合并进去，不要丢掉旧分支。
3. 每个叶节点简明扼要（一行说清结论或设计原因，带具体指标数字），不写空话套话，不用 emoji。

最近 {days} 天改动过的文件（相对 {workspace}）：
{files}"""

MARKMAP_TEMPLATE = """<!DOCTYPE html>
<html>
<head>
<meta charset="UTF-8">
<title>York Mindmap</title>
<style>
  html, body, svg {{ margin: 0; padding: 0; width: 100%; height: 100%; font-family: sans-serif; }}
</style>
<script src="https://cdn.jsdelivr.net/npm/d3@7"></script>
<script src="https://cdn.jsdelivr.net/npm/markmap-view"></script>
<script src="https://cdn.jsdelivr.net/npm/markmap-lib"></script>
</head>
<body>
<svg id="mindmap"></svg>
<script type="text/template" id="md">{markdown}</script>
<script>
  const {{ Transformer }} = window.markmap;
  const {{ Markmap }} = window.markmap;
  const transformer = new Transformer();
  const {{ root }} = transformer.transform(document.getElementById("md").textContent);
  Markmap.create("#mindmap", null, root);
</script>
</body>
</html>
"""

TIME_FMT = "%Y-%m-%d %H:%M"
FEISHU_BASE = "https://open.feishu.cn/open-apis"

SCHEMA = """
CREATE TABLE IF NOT EXISTS memory(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  ts TEXT NOT NULL,
  kind TEXT NOT NULL DEFAULT 'fact',
  content TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS events(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  title TEXT NOT NULL,
  start TEXT NOT NULL,
  remind_at TEXT,
  done INTEGER NOT NULL DEFAULT 0,
  reminded INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS seen_events(
  event_id TEXT PRIMARY KEY,
  ts TEXT NOT NULL
);
"""


def _now() -> str:
    return datetime.datetime.now().strftime(TIME_FMT)


class Store:
    """sqlite persistence for memories, events, and Feishu event de-duplication."""

    def __init__(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        # The Feishu server creates the store on the main thread and uses it from one worker thread.
        self.db = sqlite3.connect(str(path), check_same_thread=False)
        self.db.executescript(SCHEMA)

    def remember(self, content: str, kind: str = "fact") -> dict[str, Any]:
        self.db.execute(
            "INSERT INTO memory(ts, kind, content) VALUES(?,?,?)", (_now(), kind, content)
        )
        self.db.commit()
        return {"ok": True, "saved": content, "kind": kind}

    def recall(self, query: str, limit: int = 8) -> dict[str, Any]:
        rows = self.db.execute(
            "SELECT ts, kind, content FROM memory WHERE content LIKE ? ORDER BY id DESC LIMIT ?",
            ("%" + query + "%", limit),
        ).fetchall()
        return {"ok": True, "memories": [f"[{ts}] ({kind}) {content}" for ts, kind, content in rows]}

    def recent_memories(self, limit: int = RECENT_MEMORIES) -> list[str]:
        rows = self.db.execute(
            "SELECT ts, kind, content FROM memory ORDER BY id DESC LIMIT ?", (limit,)
        ).fetchall()
        return [f"[{ts}] ({kind}) {content}" for ts, kind, content in rows]

    def add_event(self, title: str, start: str, remind_before_min: int = 30) -> dict[str, Any]:
        try:
            moment = datetime.datetime.strptime(start, TIME_FMT)
        except ValueError:
            return {"ok": False, "error": f"start must be YYYY-MM-DD HH:MM, got {start!r}"}
        remind_at = (moment - datetime.timedelta(minutes=int(remind_before_min))).strftime(TIME_FMT)
        cursor = self.db.execute(
            "INSERT INTO events(title, start, remind_at) VALUES(?,?,?)", (title, start, remind_at)
        )
        self.db.commit()
        return {"ok": True, "event_id": cursor.lastrowid, "title": title, "start": start, "remind_at": remind_at}

    def list_events(self, days: int = 7) -> dict[str, Any]:
        end = (datetime.datetime.now() + datetime.timedelta(days=int(days))).strftime(TIME_FMT)
        rows = self.db.execute(
            "SELECT id, title, start FROM events WHERE start <= ? AND done = 0 ORDER BY start", (end,)
        ).fetchall()
        return {"ok": True, "events": [{"id": i, "title": t, "start": s} for i, t, s in rows]}

    def finish_event(self, event_id: int) -> dict[str, Any]:
        cursor = self.db.execute("UPDATE events SET done = 1 WHERE id = ?", (int(event_id),))
        self.db.commit()
        if not cursor.rowcount:
            return {"ok": False, "error": f"No event #{event_id}"}
        return {"ok": True, "event_id": int(event_id)}

    def due_reminders(self) -> list[tuple[int, str, str]]:
        """Unsent reminders that are due."""
        return self.db.execute(
            "SELECT id, title, start FROM events WHERE done = 0 AND reminded = 0 AND remind_at <= ?",
            (_now(),),
        ).fetchall()

    def mark_reminded(self, event_id: int) -> None:
        self.db.execute("UPDATE events SET reminded = 1 WHERE id = ?", (int(event_id),))
        self.db.commit()

    def seen_event(self, event_id: str) -> bool:
        """Claim a Feishu event id; True if it is already being handled or is complete."""
        try:
            self.db.execute("INSERT INTO seen_events(event_id, ts) VALUES(?,?)", (event_id, _now()))
        except sqlite3.IntegrityError:
            return True
        self.db.commit()
        return False

    def forget_event(self, event_id: str) -> None:
        self.db.execute("DELETE FROM seen_events WHERE event_id = ?", (event_id,))
        self.db.commit()


def _post_json(url: str, payload: dict[str, Any], headers: dict[str, str], timeout: float) -> bytes:
    request = urllib.request.Request(
        url,
        data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        headers={"Content-Type": "application/json; charset=utf-8", **headers},
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return response.read()
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", errors="replace")[:500]
        raise RuntimeError(f"HTTP {exc.code} from {url}: {body}") from exc


class Feishu:
    """Feishu self-built app client (tenant_access_token): send, reply, create docs."""

    def __init__(self) -> None:
        self.app_id = os.getenv("FEISHU_APP_ID", "")
        self.app_secret = os.getenv("FEISHU_APP_SECRET", "")
        self.default_receive_id = os.getenv("FEISHU_DEFAULT_RECEIVE_ID", "")
        self._token = ""
        self._token_expire = 0.0

    def ready(self) -> bool:
        return bool(self.app_id and self.app_secret)

    def _call(self, path: str, payload: dict[str, Any], params: dict[str, str] | None = None) -> dict[str, Any]:
        if not self.ready():
            raise RuntimeError(f"Feishu is not configured: set FEISHU_APP_ID / FEISHU_APP_SECRET in {ENV_FILE}")
        if not self._token or time.time() >= self._token_expire:
            auth = json.loads(_post_json(
                FEISHU_BASE + "/auth/v3/tenant_access_token/internal",
                {"app_id": self.app_id, "app_secret": self.app_secret}, {}, 30,
            ))
            if auth.get("code") != 0:
                raise RuntimeError(f"Feishu token request failed: {auth.get('msg')}")
            self._token = auth["tenant_access_token"]
            self._token_expire = time.time() + auth.get("expire", 3600) - 60
        url = FEISHU_BASE + path + ("?" + urllib.parse.urlencode(params) if params else "")
        data = json.loads(_post_json(url, payload, {"Authorization": "Bearer " + self._token}, 30))
        if data.get("code") != 0:
            raise RuntimeError(f"Feishu API error {data.get('code')}: {data.get('msg')}")
        return data

    def send_text(self, text: str, receive_id: str | None = None) -> dict[str, Any]:
        receive_id = receive_id or self.default_receive_id
        if not receive_id:
            return {"ok": False, "error": "No receive_id and FEISHU_DEFAULT_RECEIVE_ID is empty"}
        self._call(
            "/im/v1/messages",
            {"receive_id": receive_id, "msg_type": "text", "content": json.dumps({"text": text}, ensure_ascii=False)},
            {"receive_id_type": "open_id"},
        )
        return {"ok": True, "sent_to": receive_id}

    def reply(self, message_id: str, text: str) -> None:
        self._call(
            f"/im/v1/messages/{message_id}/reply",
            {"msg_type": "text", "content": json.dumps({"text": text}, ensure_ascii=False)},
        )

    def create_doc(self, title: str, content: str) -> dict[str, Any]:
        doc_id = self._call("/docx/v1/documents", {"title": title})["data"]["document"]["document_id"]
        lines = content.split("\n")
        for start in range(0, len(lines), 50):  # the API accepts at most 50 children per call
            children = [
                {"block_type": 2, "text": {"elements": [{"text_run": {"content": line}}]}}
                for line in lines[start:start + 50]
            ]
            self._call(f"/docx/v1/documents/{doc_id}/blocks/{doc_id}/children", {"children": children})
        return {"ok": True, "document_id": doc_id, "url": f"https://feishu.cn/docx/{doc_id}"}


class TTS:
    """GPT-SoVITS api_v2 client."""

    def __init__(self) -> None:
        self.base_url = os.getenv("TTS_BASE_URL", "").rstrip("/")
        self.ref_audio_path = os.getenv("TTS_REF_AUDIO_PATH", "")
        self.prompt_text = os.getenv("TTS_PROMPT_TEXT", "")

    def ready(self) -> bool:
        return bool(self.base_url and self.ref_audio_path)

    def speak(self, text: str) -> dict[str, Any]:
        audio = _post_json(self.base_url + "/tts", {
            "text": text,
            "text_lang": TTS_LANG,
            "ref_audio_path": self.ref_audio_path,
            "prompt_text": self.prompt_text,
            "prompt_lang": TTS_LANG,
        }, {}, 300)
        AUDIO_DIR.mkdir(parents=True, exist_ok=True)
        path = AUDIO_DIR / f"york_{int(time.time())}.wav"
        path.write_bytes(audio)
        return {"ok": True, "path": str(path)}


class Mindmap:
    """Markdown knowledge tree + standalone interactive Markmap HTML export."""

    def __init__(self, md_path: Path | None = None, html_path: Path | None = None) -> None:
        self.md_path = md_path or MINDMAP_PATH
        self.html_path = html_path or MINDMAP_HTML

    def read(self) -> dict[str, Any]:
        if not self.md_path.is_file():
            return {"ok": True, "exists": False, "markdown": ""}
        return {"ok": True, "exists": True, "markdown": self.md_path.read_text(encoding="utf-8")}

    def update(self, markdown: str) -> dict[str, Any]:
        text = markdown.strip() + "\n"
        self.md_path.parent.mkdir(parents=True, exist_ok=True)
        self.md_path.write_text(text, encoding="utf-8")
        self.html_path.write_text(
            MARKMAP_TEMPLATE.format(markdown=html.escape(text)),
            encoding="utf-8",
        )
        return {"ok": True, "md_path": str(self.md_path), "html_path": str(self.html_path)}

    def outline(self, max_Depth: int = 2) -> list[str]:
        """Top-level headings (# / ##) for compact system-prompt injection."""
        if not self.md_path.is_file():
            return []
        headings: list[str] = []
        for line in self.md_path.read_text(encoding="utf-8").splitlines():
            stripped = line.lstrip()
            if stripped.startswith("#"):
                hashes = len(stripped) - len(stripped.lstrip("#"))
                if 1 <= hashes <= max_Depth and stripped[hashes:hashes + 1] == " ":
                    headings.append(stripped)
        return headings


class Personal:
    """Bundles the stores and clients, and exposes them as agent tools and prompt context."""

    def __init__(self, db_path: Path = DB_PATH, mindmap: Mindmap | None = None) -> None:
        self.store = Store(db_path)
        self.mindmap = mindmap or Mindmap()
        self.feishu = Feishu()
        self.tts = TTS()

    def tools(self) -> list[ToolSpec]:
        string = {"type": "string"}
        optional_integer = {"type": ["integer", "null"]}
        store = self.store
        specs = [
            ToolSpec(
                "memory_save",
                "Save a long-term memory about the user. kind: fact (default), preference, or note.",
                _object_schema({"content": string, "kind": {"type": ["string", "null"], "enum": ["fact", "preference", "note", None]}}),
                store.remember,
            ),
            ToolSpec(
                "memory_search",
                "Search long-term memories by keyword (substring match). Try short keywords.",
                _object_schema({"query": string}),
                store.recall,
            ),
            ToolSpec(
                "schedule_add",
                "Add an event. start is local time 'YYYY-MM-DD HH:MM'; remind_before_min defaults to 30.",
                _object_schema({"title": string, "start": string, "remind_before_min": optional_integer}),
                store.add_event,
            ),
            ToolSpec(
                "schedule_list",
                "List unfinished events within the next N days (default 7).",
                _object_schema({"days": optional_integer}),
                store.list_events,
            ),
            ToolSpec(
                "schedule_done",
                "Mark an event as done by its id.",
                _object_schema({"event_id": {"type": "integer"}}),
                store.finish_event,
            ),
            ToolSpec(
                "mindmap_read",
                "Read the user's Markdown knowledge mindmap tree.",
                _object_schema({}),
                self.mindmap.read,
            ),
            ToolSpec(
                "mindmap_update",
                "Overwrite the user's Markdown knowledge mindmap (use #, ##, ### and - lists) and render interactive HTML.",
                _object_schema({"markdown": string}),
                self.mindmap.update,
            ),
        ]
        if self.feishu.ready():
            specs += [
                ToolSpec(
                    "feishu_send",
                    "Send a Feishu text message to the user (only to him; other recipients are not supported).",
                    _object_schema({"text": string}),
                    self.feishu.send_text,
                ),
                ToolSpec(
                    "feishu_doc_create",
                    "Create a Feishu document; content is plain text, one paragraph per line.",
                    _object_schema({"title": string, "content": string}),
                    self.feishu.create_doc,
                ),
            ]
        if self.tts.ready():
            specs.append(ToolSpec(
                "tts_speak",
                "Synthesize speech with GPT-SoVITS and return the wav file path.",
                _object_schema({"text": string}),
                self.tts.speak,
            ))
        return specs

    def context(self) -> str:
        parts = [
            "You are also the user's personal assistant. Besides coding you keep "
            "long-term memory, a schedule, and the user's knowledge mindmap (mindmap_read / mindmap_update), "
            "and can message the user on Feishu when those tools are listed. "
            "Reply in Chinese unless asked otherwise.",
            "Current local time: " + datetime.datetime.now().strftime("%Y-%m-%d %H:%M (%A)"),
            "Save lasting facts and preferences with memory_save when the user states them; "
            "use memory_search before saying you do not know something about the user.",
        ]
        if PROFILE_PATH.is_file():
            parts.append("User profile (always follow):\n" + _truncate(PROFILE_PATH.read_text(encoding="utf-8"), 6000))
        outline = self.mindmap.outline()
        if outline:
            parts.append("Knowledge mindmap topics (call mindmap_read for details):\n" + "\n".join(outline))
        memories = self.store.recent_memories()
        if memories:
            parts.append("Recent memories:\n" + "\n".join("- " + item for item in memories))
        return "\n\n".join(parts)


def build_agent(personal: Personal, *, permission_mode: str, console: Console | None = None) -> CodingAgent:
    return CodingAgent(
        workspace=WORKSPACE,
        skills_dir=SKILLS_DIR,
        llm=OpenAICompatibleLLM(max_output_tokens=MAX_OUTPUT_TOKENS, timeout=REQUEST_TIMEOUT),
        max_steps=MAX_STEPS,
        event_sink=console.event if console else (lambda message: print(message, flush=True)),
        output_sink=console.output if console else None,
        permission_mode=permission_mode,
        approval_callback=console.approve if console else None,
        context_fn=personal.context,
        extra_tools=personal.tools(),
    )


def remind(personal: Personal) -> int:
    if not personal.feishu.ready():
        print(f"Feishu is not configured in {ENV_FILE}; reminders were not sent.")
        return 1
    rows = personal.store.due_reminders()
    failed = False
    for event_id, title, start in rows:
        text = f"【日程提醒】#{event_id} {title} @ {start}"
        result = personal.feishu.send_text(text)
        if result.get("ok"):
            personal.store.mark_reminded(event_id)
        else:
            failed = True
        print(text, result)
    if not rows:
        print("没有到点的提醒。")
    return 1 if failed else 0


def recent_files(days: int = 1) -> list[str]:
    """Files under REPORT_DIRS modified since (today - (days-1)) local midnight, newest first."""
    start_date = datetime.date.today() - datetime.timedelta(days=max(1, int(days)) - 1)
    cutoff = datetime.datetime.combine(start_date, datetime.time()).timestamp()
    found: list[tuple[float, Path]] = []
    for root in REPORT_DIRS:
        for dirpath, dirnames, filenames in os.walk(root):
            base = Path(dirpath)
            dirnames[:] = [name for name in dirnames if not WorkspaceTools._ignored(base / name)]
            for name in filenames:
                path = base / name
                if WorkspaceTools._ignored(path) or WorkspaceTools._sensitive(path):
                    continue
                try:
                    mtime = path.stat().st_mtime
                except OSError:
                    continue
                if mtime >= cutoff:
                    found.append((mtime, path))
    found.sort(reverse=True)
    return [str(path.relative_to(WORKSPACE)) for _, path in found[:REPORT_MAX_FILES]]


def today_files() -> list[str]:
    return recent_files(days=1)


def report(personal: Personal) -> int:
    files = today_files()
    if not files:
        print("今天没有改动过的文件，不写日报。")
        return 0
    agent = build_agent(personal, permission_mode="read-only")
    result = agent.run(REPORT_PROMPT.format(workspace=WORKSPACE, files="\n".join(files)))
    print(result.final)
    if not result.success:
        return 1
    if personal.feishu.ready():
        print(personal.feishu.send_text("【日报草稿】\n" + result.final))
    return 0


def mindmap(personal: Personal, days: int = 7) -> int:
    files = recent_files(days=days)
    if not files:
        print(f"最近 {days} 天没有改动过的文件，不更新思维导图。")
        return 0
    agent = build_agent(personal, permission_mode="read-only")
    prompt = MINDMAP_PROMPT.format(days=days, workspace=WORKSPACE, files="\n".join(files))
    result = agent.run(prompt)
    print(result.final)
    if not result.success:
        return 1
    print(f"Markdown: {personal.mindmap.md_path}\nHTML:     {personal.mindmap.html_path}")
    return 0


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else list(argv)
    command, rest = (args[0], args[1:]) if args else ("chat", [])
    _load_env_file(ENV_FILE)
    personal = Personal()
    if command in {"chat", "ask"}:
        agent = build_agent(personal, permission_mode=LOCAL_MODE, console=Console())
        if command == "ask" and rest:
            result = agent.run(" ".join(rest))
            print(result.final)
            return 0 if result.success else 1
        if command == "chat" and not rest:
            print(f"York · {agent.llm.model} · workspace {WORKSPACE} · mode {LOCAL_MODE}")
            return _repl(agent, agent.llm)
    if command == "remind" and not rest:
        return remind(personal)
    if command == "report" and not rest:
        return report(personal)
    if command == "map" and len(rest) <= 1:
        days = int(rest[0]) if rest else 7
        return mindmap(personal, days=days)
    if command == "serve" and not rest:
        from .server import serve_ws

        return serve_ws(personal, lambda: build_agent(personal, permission_mode="read-only"))
    print(__doc__)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
