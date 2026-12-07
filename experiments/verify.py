"""Check every task: reference solution must pass public + hidden tests, empty repo must fail."""

import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

# ── 配置区 ──
TASKS_DIR = Path(__file__).resolve().parent / "tasks"


def run_tests(workspace: Path) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, "-m", "unittest", "discover", "-s", "tests", "-t", "."],
        cwd=workspace, capture_output=True, text=True, timeout=300,
    )


def check(task: Path) -> bool:
    ok = True
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp) / "ws"
        shutil.copytree(task / "repo", work)
        for hidden in (task / "hidden").iterdir():
            shutil.copy(hidden, work / "tests" / hidden.name)
        if run_tests(work).returncode == 0:
            print(f"[FAIL] {task.name}: empty repo passes tests")
            ok = False
        shutil.copytree(task / "solution", work, dirs_exist_ok=True)
        result = run_tests(work)
        last = result.stderr.strip().splitlines()[-3:]
        if result.returncode != 0:
            print(f"[FAIL] {task.parent.name}/{task.name}: solution fails\n{result.stderr[-3000:]}")
            ok = False
        else:
            print(f"[ok]   {task.parent.name}/{task.name}: {' | '.join(last)}")
    return ok


def main() -> int:
    tasks = sorted(path for path in TASKS_DIR.glob("F*/L*") if path.is_dir())
    results = [check(task) for task in tasks]
    return 0 if all(results) else 1


if __name__ == "__main__":
    raise SystemExit(main())
