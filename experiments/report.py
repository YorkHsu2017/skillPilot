"""汇总 runs/**/result.json，打印三张表。每张表上方先写列定义。"""

from __future__ import annotations

import json
from collections import defaultdict
from pathlib import Path
from statistics import mean

# ── 配置区 ──
RUNS_DIR = Path(__file__).resolve().parent / "runs"
FAMILIES = ["F1", "F2", "F3"]
LEVELS = ["L1", "L2", "L3", "L4"]
PARTNER = {"F1": "F2", "F2": "F3", "F3": "F1"}  # L4 组合任务用到的另一族


def label(record: dict) -> str:
    return "NS" if record["arm"] == "NS" else f"{record['version']}-{record['arm']}"


def load() -> dict[str, list[dict]]:
    groups: dict[str, list[dict]] = defaultdict(list)
    for path in sorted(RUNS_DIR.glob("**/result.json")):
        record = json.loads(path.read_text(encoding="utf-8"))
        groups[label(record)].append(record)
    return dict(sorted(groups.items(), key=lambda kv: (kv[0] != "NS", kv[0])))


def family_totals(records: list[dict], family: str) -> list[int]:
    """每个 rep 的族总 token；只统计 4 级都跑完的 rep。"""
    by_rep: dict[int, dict[str, int]] = defaultdict(dict)
    for r in records:
        if r["family"] == family:
            by_rep[r["rep"]][r["level"]] = r["tokens"]["total"]
    return [sum(levels.values()) for levels in by_rep.values() if len(levels) == len(LEVELS)]


def fmt(value: float | None, pattern: str = "{:,.0f}") -> str:
    return "-" if value is None else pattern.format(value)


def table_family(groups: dict[str, list[dict]]) -> None:
    print("表 1  族总 Token 与节省率")
    print("  列定义：族总Token = 一族 L1~L4 四次 run 全部 API 调用 input+output token 之和（含学习/打分调用，")
    print("          失败 run 照计），按 rep 求和后取均值，方括号为各 rep 的最小~最大；n = 完整 rep 数。")
    print("          节省率 = 1 - 该臂族总Token均值 / NS 族总Token均值；及格线 0%（与 NS 持平），负数表示更费。")
    print("          通过率 = 隐藏测试 + 模板测试全部通过的 run 数 / 该族 run 数；及格线为 NS 同族通过率。")
    ns = groups.get("NS", [])
    header = f"  {'臂':<8}{'族':<4}{'族总Token均值':>16}{'[min~max]':>24}{'n':>3}{'节省率':>9}{'通过率':>10}"
    print(header)
    for name, records in groups.items():
        for family in FAMILIES:
            totals = family_totals(records, family)
            runs = [r for r in records if r["family"] == family]
            if not runs:
                continue
            base = family_totals(ns, family)
            saving = 1 - mean(totals) / mean(base) if totals and base and name != "NS" else None
            spread = f"[{min(totals):,}~{max(totals):,}]" if totals else "-"
            passed = sum(r["passed"] for r in runs)
            print(
                f"  {name:<8}{family:<4}{fmt(mean(totals) if totals else None):>16}{spread:>24}"
                f"{len(totals):>3}{fmt(saving, '{:+.1%}'):>9}{f'{passed}/{len(runs)}':>10}"
            )
    print()


def table_level(groups: dict[str, list[dict]]) -> None:
    print("表 2  分级 Token 与回本级别")
    print("  列定义：Lk = 第 k 级 run 的总 token 均值（三族、全部 rep 平均），括号内为该级通过率。")
    print("          回本级别 = 累计均值 L1..Lk 首次 <= NS 同口径累计值的 k；'-' 表示到 L4 仍未回本。")
    ns_cum, cum_ns = [], 0.0
    for level in LEVELS:
        values = [r["tokens"]["total"] for r in groups.get("NS", []) if r["level"] == level]
        cum_ns += mean(values) if values else 0
        ns_cum.append(cum_ns)
    print(f"  {'臂':<8}" + "".join(f"{level:>22}" for level in LEVELS) + f"{'回本级别':>10}")
    for name, records in groups.items():
        cells, cum, breakeven = [], 0.0, None
        for index, level in enumerate(LEVELS):
            runs = [r for r in records if r["level"] == level]
            if not runs:
                cells.append(f"{'-':>22}")
                continue
            avg = mean(r["tokens"]["total"] for r in runs)
            cum += avg
            if name != "NS" and breakeven is None and cum <= ns_cum[index]:
                breakeven = level
            rate = sum(r["passed"] for r in runs) / len(runs)
            cells.append(f"{f'{avg:,.0f} ({rate:.0%})':>22}")
        print(f"  {name:<8}" + "".join(cells) + f"{(breakeven or '-') if name != 'NS' else '':>10}")
    print()


def table_diag(groups: dict[str, list[dict]]) -> None:
    print("表 3  诊断（L2~L4 的 run）")
    print("  列定义：学习Token = 每 run 学习阶段（_maybe_learn 及其中的 skill 打分）token 均值；学习占比 = 学习Token/总Token。")
    print("          轮数 = 每 run agent 阶段 API 调用次数均值；本族/伙伴/别族 = 每 run 注入的 skill 个数均值，")
    print("          伙伴族只在 L4 计（F1L4->F2, F2L4->F3, F3L4->F1），其余算别族；命中率 = 注入了本族 skill 的 run 比例。")
    print("          缓存 = agent 阶段 input 中网关报告的 cached token 占比（网关不报则为 0）。")
    print(f"  {'臂':<8}{'学习Token':>12}{'学习占比':>10}{'轮数':>8}{'本族':>7}{'伙伴':>7}{'别族':>7}{'命中率':>9}{'缓存':>8}")
    for name, records in groups.items():
        runs = [r for r in records if r["level"] != "L1"]
        if not runs:
            continue
        own = partner = other = hits = 0
        for r in runs:
            fams = [item["family"] for item in r["injected"]]
            mine = fams.count(r["family"])
            buddy = fams.count(PARTNER[r["family"]]) if r["level"] == "L4" else 0
            own += mine
            partner += buddy
            other += len(fams) - mine - buddy
            hits += mine > 0
        learn = mean(r["tokens"]["learn"]["input"] + r["tokens"]["learn"]["output"] for r in runs)
        total = mean(r["tokens"]["total"] for r in runs)
        agent_in = sum(r["tokens"]["agent"]["input"] for r in runs)
        cached = sum(r["tokens"]["agent"]["cached"] for r in runs) / agent_in if agent_in else 0
        n = len(runs)
        print(
            f"  {name:<8}{learn:>12,.0f}{(learn / total if total else 0):>10.1%}"
            f"{mean(r['tokens']['agent']['calls'] for r in runs):>8.1f}"
            f"{own / n:>7.2f}{partner / n:>7.2f}{other / n:>7.2f}{hits / n:>9.0%}{cached:>8.1%}"
        )
    print()


def main() -> int:
    groups = load()
    if not groups:
        print(f"no results under {RUNS_DIR}")
        return 1
    models = sorted({f"{r['model']} ({r['provider']})" for rs in groups.values() for r in rs})
    print("模型：" + ", ".join(models) + "\n")
    table_family(groups)
    table_level(groups)
    table_diag(groups)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
