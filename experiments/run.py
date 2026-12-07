"""Skill-Enabled / No-Skill 对照实验 runner。

三臂：NS = 空 skill 库、不学习；AL = --learn 自动学习，skill 库在一条链（同一 rep）内跨级跨族累积；
OR = 人工预写 skill（L1 无、L2/L3 用 oracle/core、L4 用 oracle/extended）。
执行顺序按级别：每个 rep 先跑完三族 L1，再 L2、L3、L4；族顺序随 rep 轮换。
每次 run 用任务模板的全新副本作 workspace；结束后在临时副本里用模板测试 + 隐藏测试判分。
已有 result.json 的 run 自动跳过，可断点续跑。NS 不受 skillPilot 修复影响，只跑一次（runs/NS）。
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT.parent))

from skillPilot.agent import CodingAgent  # noqa: E402
from skillPilot.cli import _load_env_file  # noqa: E402
from skillPilot.llm import OpenAICompatibleLLM  # noqa: E402
from skillPilot.skills import SkillStore  # noqa: E402

# ── 配置区 ──
TASKS_DIR = ROOT / "tasks"
ORACLE_DIR = ROOT / "oracle"
RUNS_DIR = ROOT / "runs"
ENV_FILE = ROOT.parent / ".env"
VERSION = "v0"  # v0 = 现状代码；修完注入阈值 / 学习逻辑后改成 v1，只跑 AL、OR
ARMS = ["NS", "AL", "OR"]
FAMILIES = ["F1", "F2", "F3"]
LEVELS = ["L1", "L2", "L3", "L4"]
REPS = [0, 1, 2]
MAX_STEPS = 30
MAX_OUTPUT_TOKENS = 32768  # skillPilot 默认 8192：glm-5.3-flash 有 41% 的 run 单轮撞上限后直接夭折
REQUEST_TIMEOUT = 1200  # 秒；默认 300 秒生成不完 1 万+ token 的长回复，会变成网关超时失败
GRADE_TIMEOUT = 300
PROMPT_SUFFIX = " Make all tests pass; run them with `python -m unittest`."
ORACLE_STAGE = {"L1": None, "L2": "core", "L3": "core", "L4": "extended"}


def family_order(rep: int) -> list[str]:
    shift = rep % len(FAMILIES)
    return FAMILIES[shift:] + FAMILIES[:shift]


def run_dir(arm: str, rep: int, family: str, level: str) -> Path:
    base = RUNS_DIR / "NS" if arm == "NS" else RUNS_DIR / VERSION / arm
    return base / f"rep{rep}" / f"{family}_{level}"


def load_oracle(path: Path) -> dict:
    header, body = path.read_text(encoding="utf-8").split("\n---\n", 1)
    fields = dict(line.split(": ", 1) for line in header.strip().splitlines())
    return {
        "name": fields["name"],
        "description": fields["description"],
        "tags": [tag.strip() for tag in fields["tags"].split(",")],
        "body": body,
        "source_task": "oracle",
    }


def instrument(llm: OpenAICompatibleLLM) -> tuple[list[dict], dict]:
    """记录每次 API 调用的 usage，并按 phase（agent / learn）打标。"""
    calls: list[dict] = []
    phase = {"name": "agent"}
    original = llm._request_json

    def wrapped(method, path, payload=None):
        data = original(method, path, payload)
        usage = data.get("usage") or {}
        details = usage.get("prompt_tokens_details") or usage.get("input_tokens_details") or {}
        calls.append({
            "phase": phase["name"],
            "path": path,
            "input": int(usage.get("input_tokens", usage.get("prompt_tokens", 0)) or 0),
            "output": int(usage.get("output_tokens", usage.get("completion_tokens", 0)) or 0),
            "cached": int(details.get("cached_tokens", 0) or 0),
        })
        return data

    llm._request_json = wrapped
    return calls, phase


def build_agent(ws: Path, skills_dir: Path, learn: bool, log) -> tuple[CodingAgent, list[dict]]:
    # .env 只在构造期间放进环境变量，避免 API key 泄漏给 agent 启动的子进程
    saved = dict(os.environ)
    try:
        _load_env_file(ENV_FILE)
        llm = OpenAICompatibleLLM(max_output_tokens=MAX_OUTPUT_TOKENS, timeout=REQUEST_TIMEOUT)
        calls, phase = instrument(llm)
        agent = CodingAgent(
            workspace=ws,
            skills_dir=skills_dir,
            llm=llm,
            max_steps=MAX_STEPS,
            event_sink=log,
            output_sink=log,
            progress=False,
            enable_skill_evolution=learn,
            permission_mode="auto",
        )
    finally:
        os.environ.clear()
        os.environ.update(saved)
    original_learn = agent._maybe_learn

    def learn_phase(*args):
        phase["name"] = "learn"
        try:
            return original_learn(*args)
        finally:
            phase["name"] = "agent"

    agent._maybe_learn = learn_phase
    return agent, calls


def grade(task: Path, ws: Path) -> tuple[dict, str]:
    """模板测试（防止 agent 改测试）+ 隐藏测试，全部通过才算 passed。"""
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp) / "ws"
        shutil.copytree(ws, work, ignore=shutil.ignore_patterns(".skillPilot", "__pycache__"))
        shutil.rmtree(work / "tests", ignore_errors=True)
        shutil.copytree(task / "repo" / "tests", work / "tests")
        for hidden in (task / "hidden").iterdir():
            shutil.copy(hidden, work / "tests" / hidden.name)
        try:
            proc = subprocess.run(
                [sys.executable, "-m", "unittest", "discover", "-s", "tests", "-t", "."],
                cwd=work, capture_output=True, text=True, timeout=GRADE_TIMEOUT,
            )
            output, code = proc.stderr + proc.stdout, proc.returncode
        except subprocess.TimeoutExpired:
            output, code = "grading timed out", -1
    ran = re.search(r"Ran (\d+) tests?", output)
    failed = sum(int(n) for n in re.findall(r"(?:failures|errors)=(\d+)", output))
    return {"passed": code == 0, "tests_ran": int(ran.group(1)) if ran else 0, "tests_failed": failed}, output


def tokens_by_phase(calls: list[dict]) -> dict:
    summary = {}
    for phase in ("agent", "learn"):
        items = [c for c in calls if c["phase"] == phase]
        summary[phase] = {
            "input": sum(c["input"] for c in items),
            "output": sum(c["output"] for c in items),
            "cached": sum(c["cached"] for c in items),
            "calls": len(items),
        }
    summary["total"] = sum(summary[p]["input"] + summary[p]["output"] for p in ("agent", "learn"))
    return summary


def run_one(arm: str, rep: int, family: str, level: str, prompt: str, order: int) -> None:
    task = TASKS_DIR / family / level
    out = run_dir(arm, rep, family, level)
    if (out / "result.json").exists():
        return
    if out.exists():
        shutil.rmtree(out)  # 上次中断留下的半成品 run 目录（本脚本生成）
    ws = out / "ws"
    shutil.copytree(task / "repo", ws)

    if arm == "AL":
        chain = RUNS_DIR / VERSION / "AL" / f"rep{rep}"
        skills_dir, family_file = chain / "skills", chain / "skill_family.json"
    else:
        skills_dir, family_file = out / "skills", out / "skill_family.json"
    skill_family = json.loads(family_file.read_text()) if family_file.exists() else {}
    if arm == "OR" and ORACLE_STAGE[level]:
        store = SkillStore(skills_dir)
        for path in sorted((ORACLE_DIR / ORACLE_STAGE[level]).glob("*.md")):
            skill_family[store.create(**load_oracle(path)).id] = path.stem
    store_size = len(SkillStore(skills_dir).list())

    log_handle = open(out / "events.log", "w", encoding="utf-8")

    def log(message: str) -> None:
        log_handle.write(message + "\n")
        log_handle.flush()

    agent, calls = build_agent(ws, skills_dir, arm == "AL", log)
    started = time.time()
    result, crash = None, None
    try:
        result = agent.run(prompt + PROMPT_SUFFIX)
    except Exception as exc:  # 记录后继续下一个 run，不让单次崩溃中断整批
        crash = repr(exc)
    elapsed = round(time.time() - started, 1)
    log_handle.close()

    if arm == "AL" and result and result.lifecycle_action == "create":
        skill_family[result.lifecycle_skill_id] = family
    family_file.parent.mkdir(parents=True, exist_ok=True)
    family_file.write_text(json.dumps(skill_family, indent=2))

    scores, grade_output = grade(task, ws)
    selected = result.selected_skill_ids if result else []
    record = {
        "version": "-" if arm == "NS" else VERSION,
        "arm": arm,
        "rep": rep,
        "family": family,
        "level": level,
        "order": order,
        "model": agent.llm.model,
        "provider": agent.llm.api_style,
        **scores,
        "self_success": bool(result and result.success),
        "error": crash or (result.error if result else None),
        "tokens": tokens_by_phase(calls),
        "tool_calls": len(result.tool_calls) if result else 0,
        "store_size": store_size,
        "injected": [{"id": sid, "family": skill_family.get(sid, "?")} for sid in selected],
        "lifecycle_action": result.lifecycle_action if result else "none",
        "lifecycle_skill_id": result.lifecycle_skill_id if result else None,
        "seconds": elapsed,
    }
    (out / "calls.json").write_text(json.dumps(calls, indent=1))
    (out / "grade.txt").write_text(grade_output, encoding="utf-8")
    (out / "final.txt").write_text(result.final if result else crash or "", encoding="utf-8")
    (out / "result.json").write_text(json.dumps(record, indent=2, ensure_ascii=False))
    print(
        f"{record['version']:>2} {arm} rep{rep} {family}_{level}: "
        f"passed={scores['passed']} tokens={record['tokens']['total']} "
        f"injected={[i['family'] for i in record['injected']]} {elapsed}s",
        flush=True,
    )


def main() -> int:
    os.environ["PATH"] = str(Path(sys.executable).parent) + os.pathsep + os.environ.get("PATH", "")
    prompts = json.loads((TASKS_DIR / "prompts.json").read_text(encoding="utf-8"))
    for arm in ARMS:
        for rep in REPS:
            order = 0
            for level in LEVELS:
                for family in family_order(rep):
                    run_one(arm, rep, family, level, prompts[f"{family}/{level}"], order)
                    order += 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
