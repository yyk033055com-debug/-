# AI 服务
import json
import os
import logging
import re
from openai import OpenAI

from app.utils.prompt_loader import load_prompt

logger = logging.getLogger(__name__)

DEEPSEEK_BASE_URL = "https://api.deepseek.com/v1"
DEEPSEEK_MODEL = "deepseek-chat"

def _get_client() -> OpenAI:
    api_key = os.environ.get("DEEPSEEK_API_KEY")
    if not api_key:
        raise ValueError("DEEPSEEK_API_KEY environment variable not set")
    return OpenAI(api_key=api_key, base_url=DEEPSEEK_BASE_URL)

_API_SYSTEM_PROMPT = (
    "你是自动化测试专家。根据用户描述生成可执行的 Pytest + Requests 接口测试代码。"
    "必须包含 import requests，测试函数以 test_ 开头，只返回 Python 代码，不要解释。"
)

_PLAYWRIGHT_SYSTEM_PROMPT = (
    "你是自动化测试专家。根据用户描述生成可执行的 Playwright **同步** Python 脚本。\n"
    "硬性要求：\n"
    "1. 仅使用 playwright.sync_api.sync_playwright，禁止使用 pytest、禁止 @pytest.fixture、禁止 import pytest\n"
    "2. 必须包含 if __name__ == \"__main__\": 入口并调用 run_test()\n"
    "3. 标题/文本断言必须用 assert，例如: assert \"期望文字\" in page.title(), f\"实际标题: {page.title()}\"\n"
    "4. 禁止使用 expect(...).to_have_title(lambda ...) 或任何 lambda 断言\n"
    "5. chromium headless=True；失败时 page.screenshot(path=\"failure_screenshot.png\") 后 raise\n"
    "6. 全部断言通过后在 stdout 打印 Test passed.\n"
    "7. 只返回完整 Python 代码，不要 markdown 说明"
)


def generate_test_code(input_text: str, test_type: str) -> str:
    """
    Generate test code using DeepSeek API based on natural language description.

    Args:
        input_text: Natural language description of the test.
        test_type: Type of test (e.g., "requests", "playwright").

    Returns:
        Generated test code as a string.
    """
    normalized = (test_type or "api").lower()
    if normalized in ("ui", "playwright"):
        system_prompt = _PLAYWRIGHT_SYSTEM_PROMPT
    else:
        system_prompt = _API_SYSTEM_PROMPT
    user_message = input_text

    try:
        client = _get_client()
        response = client.chat.completions.create(
            model=DEEPSEEK_MODEL,
            messages=[
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_message},
            ],
            temperature=0.2,
            max_tokens=2048,
        )
        code = response.choices[0].message.content.strip()
        code = _strip_code_fence(code)
        logger.info("Successfully generated test code")
        return code
    except Exception as e:
        logger.error(f"Failed to generate test code: {e}")
        raise

def analyze_failure(log: str, code: str) -> str:
    """
    Analyze test failure using DeepSeek API.

    Args:
        log: The test execution log (stdout/stderr).
        code: The test code that was executed.

    Returns:
        Analysis and fix suggestions as a string.
    """
    system_prompt = (
        "你是自动化测试专家，分析以下测试代码和运行日志，找出失败原因并给出修复建议。"
        "只返回分析和建议，不要额外解释。"
    )
    user_message = f"测试代码:\n{code}\n\n运行日志:\n{log}"

    try:
        client = _get_client()
        response = client.chat.completions.create(
            model=DEEPSEEK_MODEL,
            messages=[
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_message},
            ],
            temperature=0.2,
            max_tokens=2048,
        )
        analysis = response.choices[0].message.content.strip()
        logger.info("Successfully analyzed failure")
        return analysis
    except Exception as e:
        logger.error(f"Failed to analyze failure: {e}")
        raise


def analyze_bug_from_log(failure_log: str) -> dict[str, str]:
    """
    Generate a bug title and description from a test failure log.

    Args:
        failure_log: Test execution failure output.

    Returns:
        Dict with ``title`` and ``description`` keys.
    """
    system_prompt = (
        "你是软件测试与缺陷管理专家。根据测试失败日志，生成简洁的 Bug 标题和详细描述。"
        '只返回 JSON：{"title": "...", "description": "..."}，不要 markdown 或其他文字。'
    )
    user_message = f"失败日志:\n{failure_log}"

    try:
        client = _get_client()
        response = client.chat.completions.create(
            model=DEEPSEEK_MODEL,
            messages=[
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_message},
            ],
            temperature=0.2,
            max_tokens=1024,
        )
        content = response.choices[0].message.content.strip()
        parsed = _parse_bug_json(content)
        logger.info("Successfully generated bug summary from failure log")
        return parsed
    except Exception as e:
        logger.error(f"Failed to analyze bug from log: {e}")
        raise


def _strip_code_fence(text: str) -> str:
    """Remove markdown code fences from model output."""
    text = text.strip()
    if text.startswith("```"):
        text = re.sub(r"^```(?:python)?\s*", "", text)
        text = re.sub(r"\s*```$", "", text)
    return text.strip()


def _chat_json(system_prompt: str, user_message: str, max_tokens: int = 4096) -> str:
    client = _get_client()
    response = client.chat.completions.create(
        model=DEEPSEEK_MODEL,
        messages=[
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_message},
        ],
        temperature=0.2,
        max_tokens=max_tokens,
    )
    return response.choices[0].message.content.strip()


def _parse_json_content(content: str):
    text = content.strip()
    if text.startswith("```"):
        text = re.sub(r"^```(?:json)?\s*", "", text)
        text = re.sub(r"\s*```$", "", text)
    return json.loads(text)


def parse_requirement_json(text: str) -> dict:
    """Parse requirement text chunk into structured JSON."""
    try:
        raw = _chat_json(
            load_prompt("SYSTEM_PROMPT_PARSE_REQUIREMENT"),
            f"## 输入\n{text}",
            max_tokens=4096,
        )
        data = _parse_json_content(raw)
        if not isinstance(data, dict):
            raise ValueError("Expected JSON object")
        return data
    except Exception as e:
        logger.error("Failed to parse requirement JSON: %s", e)
        raise


def generate_cases_batch_json(parsed_content: dict, max_cases: int = 15) -> list[dict]:
    """Generate test cases for entire parsed requirement in one AI call."""
    try:
        payload = json.dumps(parsed_content, ensure_ascii=False)
        user_message = (
            f"## 约束\n最多生成 {max_cases} 条用例，覆盖不同功能点。\n\n"
            f"## 输入\n{payload}\n\n请开始分析："
        )
        raw = _chat_json(
            load_prompt("SYSTEM_PROMPT_GENERATE_CASES_BATCH"),
            user_message,
            max_tokens=8192,
        )
        data = _parse_json_content(raw)
        if isinstance(data, dict) and "cases" in data:
            data = data["cases"]
        if not isinstance(data, list):
            raise ValueError("Expected JSON array of cases")
        return data[:max_cases]
    except Exception as e:
        logger.error("Failed to generate cases batch JSON: %s", e)
        raise


def generate_cases_json(feature: dict, max_cases: int = 10) -> list[dict]:
    """Generate test cases for a single feature."""
    try:
        payload = json.dumps(feature, ensure_ascii=False)
        user_message = (
            f"## 约束\n本批次最多生成 {max_cases} 条用例。\n\n"
            f"## 输入\n{payload}\n\n请开始分析："
        )
        raw = _chat_json(
            load_prompt("SYSTEM_PROMPT_GENERATE_CASES"),
            user_message,
            max_tokens=4096,
        )
        data = _parse_json_content(raw)
        if isinstance(data, dict) and "cases" in data:
            data = data["cases"]
        if not isinstance(data, list):
            raise ValueError("Expected JSON array of cases")
        return data[:max_cases]
    except Exception as e:
        logger.error("Failed to generate cases JSON: %s", e)
        raise


def review_case_json(case: dict) -> dict:
    """Review a test case; returns score and suggestions."""
    try:
        payload = json.dumps(case, ensure_ascii=False)
        raw = _chat_json(
            load_prompt("SYSTEM_PROMPT_REVIEW_CASE"),
            f"## 输入\n{payload}",
            max_tokens=1024,
        )
        data = _parse_json_content(raw)
        score = int(data.get("score", 5))
        suggestions = data.get("suggestions", "")
        if isinstance(suggestions, list):
            suggestions = json.dumps(suggestions, ensure_ascii=False)
        return {"score": max(1, min(10, score)), "suggestions": str(suggestions)}
    except Exception as e:
        logger.error("Failed to review case: %s", e)
        raise


def optimize_case_json(case: dict) -> dict:
    """Return non-destructive optimization suggestions."""
    try:
        payload = json.dumps(case, ensure_ascii=False)
        raw = _chat_json(
            load_prompt("SYSTEM_PROMPT_OPTIMIZE_CASE"),
            f"## 输入\n{payload}",
            max_tokens=2048,
        )
        data = _parse_json_content(raw)
        if isinstance(data, dict) and "suggestions" in data:
            return data
        return {"suggestions": []}
    except Exception as e:
        logger.error("Failed to optimize case: %s", e)
        raise


def _parse_bug_json(content: str) -> dict[str, str]:
    """Extract title and description from model output."""
    text = content.strip()
    if text.startswith("```"):
        text = re.sub(r"^```(?:json)?\s*", "", text)
        text = re.sub(r"\s*```$", "", text)

    try:
        data = json.loads(text)
        if isinstance(data, dict) and "title" in data and "description" in data:
            return {
                "title": str(data["title"]).strip(),
                "description": str(data["description"]).strip(),
            }
    except json.JSONDecodeError:
        pass

    return {"title": "测试失败", "description": content}
