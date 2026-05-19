"""Load prompt templates from .ai/system_prompts.txt."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path

PROMPTS_PATH = Path(__file__).resolve().parent.parent.parent / ".ai" / "system_prompts.txt"


@lru_cache(maxsize=1)
def _read_prompts_file() -> str:  # noqa: B019 — intentional cache for prompts file
    if not PROMPTS_PATH.is_file():
        raise FileNotFoundError(f"Prompts file not found: {PROMPTS_PATH}")
    return PROMPTS_PATH.read_text(encoding="utf-8")


def load_prompt(key: str) -> str:
    """
    Load a prompt block by key, e.g. ``SYSTEM_PROMPT_GENERATE_CASES``.

    Blocks are delimited by lines like ``===KEY===``.
    """
    content = _read_prompts_file()
    marker = f"==={key}==="
    start = content.find(marker)
    if start < 0:
        raise KeyError(f"Prompt key not found: {key}")
    start += len(marker)
    rest = content[start:]
    # Next block starts at ===SOME_KEY===
    end = rest.find("\n===")
    block = rest[:end] if end >= 0 else rest
    return block.strip()


def reload_prompts() -> None:
    """Clear cache after editing system_prompts.txt (tests / dev)."""
    _read_prompts_file.cache_clear()
