# 执行器
import os
import sys
import subprocess
import tempfile
import shutil
from typing import Tuple


def _run_subprocess(
    cmd: list,
    cwd: str = None,
    timeout: int = 60,
) -> Tuple[str, str]:
    """Run a subprocess and return (status, log)."""
    try:
        result = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=timeout,
            cwd=cwd,
        )
        log = (result.stdout or "") + (result.stderr or "")
        status = _status_from_result(result.returncode, log)
        return status, log
    except subprocess.TimeoutExpired:
        return "timeout", "Execution timed out after {} seconds.".format(timeout)
    except FileNotFoundError as e:
        return "error", "Command not found: {}".format(e)
    except Exception as e:
        return "error", str(e)


def _status_from_result(returncode: int, log: str) -> str:
    """Map process exit code to status; detect pytest false positives."""
    log_lower = log.lower()
    if returncode != 0:
        return "failed"
    if "no tests ran" in log_lower or "collected 0 items" in log_lower:
        return "failed"
    return "passed"


def run_pytest(code: str) -> Tuple[str, str]:
    """Run pytest on the given code and return (status, log)."""
    with tempfile.NamedTemporaryFile(
        mode="w", suffix=".py", delete=False, encoding="utf-8"
    ) as f:
        f.write(code)
        temp_path = f.name

    try:
        return _run_subprocess(
            [sys.executable, "-m", "pytest", temp_path, "-v", "--tb=short"],
            timeout=60,
        )
    finally:
        try:
            os.unlink(temp_path)
        except OSError:
            pass


def _playwright_run_command(code: str, script_path: str) -> list:
    """Choose runner: standalone script via python, else pytest."""
    if 'if __name__' in code and "__main__" in code:
        return [sys.executable, script_path]
    if "def test_" in code or "import pytest" in code or "@pytest" in code:
        return [sys.executable, "-m", "pytest", script_path, "-v", "--tb=short"]
    return [sys.executable, script_path]


def run_playwright(code: str) -> Tuple[str, str, str]:
    """Run a Playwright script and return (status, log, screenshot_path)."""
    temp_dir = tempfile.mkdtemp()
    script_path = os.path.join(temp_dir, "script.py")
    with open(script_path, "w", encoding="utf-8") as f:
        f.write(code)

    try:
        cmd = _playwright_run_command(code, script_path)
        status, log = _run_subprocess(cmd, cwd=temp_dir, timeout=120)

        uses_pytest = "-m" in cmd and "pytest" in cmd
        if status == "passed" and not uses_pytest and 'if __name__' not in code:
            status = "failed"
            log += "\n[executor] 脚本缺少 if __name__ == '__main__' 入口，测试未实际执行。"

        screenshot_path = ""
        for name in ("failure_screenshot.png", "screenshot.png"):
            candidate = os.path.join(temp_dir, name)
            if os.path.isfile(candidate):
                preserved = tempfile.NamedTemporaryFile(
                    suffix=".png", delete=False
                )
                preserved.close()
                shutil.copy2(candidate, preserved.name)
                screenshot_path = preserved.name
                break
        return status, log, screenshot_path
    finally:
        try:
            shutil.rmtree(temp_dir)
        except OSError:
            pass
