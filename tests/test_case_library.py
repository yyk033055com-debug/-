"""Tests for case library utilities (no live DeepSeek calls)."""

import tempfile
from pathlib import Path

import pytest

from app.services.case_library_service import (
    dedupe_cases,
    merge_parsed_chunks,
    normalize_case_payload,
    split_text_chunks,
)
from app.utils.document_parser import DocumentParser


def test_split_markdown_chunks():
    text = "## Module A\n\n" + ("Content A " * 500) + "\n\n## Module B\n\nContent B"
    chunks = split_text_chunks(text, "md")
    assert len(chunks) >= 1
    assert any("Module A" in c for c in chunks)


def test_merge_parsed_chunks():
    a = {
        "title": "Proj",
        "modules": [{"name": "Login", "features": [{"name": "Sign in", "description": "d"}]}],
    }
    b = {
        "title": "Proj",
        "modules": [{"name": "Login", "features": [{"name": "Sign out", "description": "d2"}]}],
    }
    merged = merge_parsed_chunks([a, b])
    assert merged["title"] == "Proj"
    names = [f["name"] for f in merged["modules"][0]["features"]]
    assert "Sign in" in names and "Sign out" in names


def test_dedupe_cases():
    cases = [
        {"title": "T1", "steps": [{"step": 1, "action": "a", "expected": "b"}]},
        {"title": "T1", "steps": [{"step": 1, "action": "a", "expected": "b"}]},
        {"title": "T2", "steps": []},
    ]
    assert len(dedupe_cases(cases)) == 2


def test_normalize_case_payload_adds_steps():
    raw = {"title": "Hello", "test_type": "api"}
    out = normalize_case_payload(raw)
    assert out["steps"]
    assert out["nl_description"]


def test_document_parser_markdown():
    parser = DocumentParser()
    with tempfile.NamedTemporaryFile(mode="w", suffix=".md", delete=False, encoding="utf-8") as f:
        f.write("# Title\n\nBody text")
        path = f.name
    try:
        text = parser.extract_text(path, "md")
        assert "Body text" in text
    finally:
        Path(path).unlink(missing_ok=True)
