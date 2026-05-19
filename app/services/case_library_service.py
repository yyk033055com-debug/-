"""Orchestration for requirement import and test case library."""

from __future__ import annotations

import hashlib
import logging
import os
import re
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any, Optional

from sqlalchemy.orm import Session

from app.database import CaseVersion, Requirement, SessionLocal, TestCase
from app.services.deepseek_service import (
    generate_cases_batch_json,
    generate_cases_json,
    generate_test_code,
    parse_requirement_json,
)
from app.utils.document_parser import DocumentParser

logger = logging.getLogger(__name__)

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
REQUIREMENTS_DIR = PROJECT_ROOT / "static" / "requirements"
MAX_CHUNK_CHARS = 6000
DEFAULT_MAX_CASES_PER_FEATURE = 5
DEFAULT_BATCH_MAX_CASES = 12
MAX_FEATURES_IN_BATCH = 15

VALID_TEST_TYPES = frozenset({"api", "ui", "performance", "security"})
VALID_PRIORITIES = frozenset({"low", "medium", "high", "critical"})
VALID_CASE_STATUSES = frozenset({"draft", "active", "deprecated"})

_parser = DocumentParser()


def _estimate_tokens(text: str) -> int:
    return max(1, len(text) // 3)


def split_text_chunks(text: str, file_type: str) -> list[str]:
    if not text or not text.strip():
        return []
    ft = (file_type or "md").lower()
    if ft == "md":
        parts = re.split(r"(?=^#{2,3}\s)", text, flags=re.MULTILINE)
        chunks = [p.strip() for p in parts if p.strip()]
    else:
        parts = re.split(r"\n{2,}", text)
        chunks = [p.strip() for p in parts if p.strip()]
    if not chunks:
        chunks = [text]
    merged: list[str] = []
    buf = ""
    for part in chunks:
        if len(part) > MAX_CHUNK_CHARS:
            if buf:
                merged.append(buf)
                buf = ""
            for i in range(0, len(part), MAX_CHUNK_CHARS):
                merged.append(part[i : i + MAX_CHUNK_CHARS])
            continue
        candidate = f"{buf}\n\n{part}".strip() if buf else part
        if len(candidate) <= MAX_CHUNK_CHARS:
            buf = candidate
        else:
            if buf:
                merged.append(buf)
            buf = part
    if buf:
        merged.append(buf)
    return merged or [text[:MAX_CHUNK_CHARS]]


def merge_parsed_chunks(chunks: list[dict]) -> dict:
    title = ""
    modules: list[dict] = []
    module_index: dict[str, dict] = {}
    for chunk in chunks:
        if not chunk:
            continue
        if not title and chunk.get("title"):
            title = chunk["title"]
        for mod in chunk.get("modules") or []:
            name = (mod.get("name") or "默认模块").strip()
            if name not in module_index:
                module_index[name] = {"name": name, "features": []}
                modules.append(module_index[name])
            existing = {
                (f.get("name") or "").strip(): f
                for f in module_index[name]["features"]
            }
            for feat in mod.get("features") or []:
                fname = (feat.get("name") or "").strip()
                if fname and fname in existing:
                    old = existing[fname]
                    ac = list(old.get("acceptance_criteria") or [])
                    ac.extend(feat.get("acceptance_criteria") or [])
                    old["acceptance_criteria"] = list(dict.fromkeys(ac))
                    if feat.get("description"):
                        old["description"] = feat["description"]
                else:
                    module_index[name]["features"].append(feat)
                    if fname:
                        existing[fname] = feat
    return {"title": title or "未命名需求", "modules": modules}


def assign_feature_ids(parsed: dict) -> dict:
    modules = parsed.get("modules") or []
    for mi, mod in enumerate(modules):
        mod_slug = re.sub(r"[^A-Za-z0-9]+", "", mod.get("name") or f"M{mi}")[:8].upper() or f"M{mi}"
        for fi, feat in enumerate(mod.get("features") or []):
            feat["id"] = feat.get("id") or f"{mod_slug}-F{fi + 1:02d}"
    return parsed


def dedupe_cases(cases: list[dict]) -> list[dict]:
    seen: set[str] = set()
    out: list[dict] = []
    for case in cases:
        steps = case.get("steps") or []
        steps_str = json_steps_preview(steps)
        key = hashlib.sha256(
            f"{case.get('title', '')}:{steps_str}".encode("utf-8")
        ).hexdigest()
        if key in seen:
            continue
        seen.add(key)
        out.append(case)
    return out


def json_steps_preview(steps: Any) -> str:
    import json

    raw = json.dumps(steps, ensure_ascii=False) if steps else ""
    return raw[:50]


def case_to_snapshot(case: TestCase) -> dict:
    return {
        "title": case.title,
        "description": case.description,
        "test_type": case.test_type,
        "priority": case.priority,
        "preconditions": case.preconditions,
        "steps": case.steps,
        "expected_result": case.expected_result,
        "tags": case.tags,
        "status": case.status,
        "source_type": case.source_type,
        "nl_description": case.nl_description,
        "requirement_id": case.requirement_id,
        "feature_ref": case.feature_ref,
        "version": case.version,
    }


def snapshot_version(db: Session, case: TestCase, change_log: str = "") -> None:
    version_row = CaseVersion(
        case_id=case.id,
        version=case.version,
        content_snapshot=case_to_snapshot(case),
        change_log=change_log or f"Snapshot before version {case.version + 1}",
    )
    db.add(version_row)


def normalize_case_payload(raw: dict, requirement_id: Optional[int] = None, feature_ref: Optional[str] = None) -> dict:
    test_type = (raw.get("test_type") or "api").lower()
    if test_type not in VALID_TEST_TYPES:
        test_type = "api"
    priority = (raw.get("priority") or "medium").lower()
    if priority not in VALID_PRIORITIES:
        priority = "medium"
    steps = raw.get("steps") or []
    if not steps:
        steps = [{"step": 1, "action": raw.get("title", "执行测试"), "expected": raw.get("expected_result", "符合预期")}]
    nl = raw.get("nl_description") or raw.get("description") or raw.get("title") or ""
    return {
        "title": (raw.get("title") or "未命名用例")[:200],
        "description": raw.get("description"),
        "test_type": test_type,
        "priority": priority,
        "preconditions": raw.get("preconditions"),
        "steps": steps,
        "expected_result": raw.get("expected_result"),
        "tags": raw.get("tags") or [],
        "status": "draft",
        "source_type": "ai_generated" if requirement_id else "manual",
        "nl_description": nl,
        "requirement_id": requirement_id,
        "feature_ref": feature_ref or raw.get("feature_ref"),
    }


def save_uploaded_file(filename: str, content: bytes) -> tuple[str, str]:
    ext = Path(filename).suffix.lower().lstrip(".")
    if ext not in DocumentParser.SUPPORTED:
        raise ValueError(f"Unsupported file type: {ext}")
    if len(content) > DocumentParser.MAX_BYTES:
        raise ValueError("File exceeds 10MB limit")
    REQUIREMENTS_DIR.mkdir(parents=True, exist_ok=True)
    stored_name = f"{uuid.uuid4().hex}.{ext}"
    rel_path = f"static/requirements/{stored_name}"
    abs_path = PROJECT_ROOT / rel_path
    abs_path.parent.mkdir(parents=True, exist_ok=True)
    abs_path.write_bytes(content)
    return rel_path, ext


def create_requirement_from_upload(db: Session, filename: str, content: bytes) -> Requirement:
    file_path, file_type = save_uploaded_file(filename, content)
    req = Requirement(
        title=Path(filename).stem[:200],
        file_path=file_path,
        file_type=file_type,
        parse_status="uploaded",
    )
    db.add(req)
    db.commit()
    db.refresh(req)
    return req


def run_parse(requirement_id: int, db: Session) -> None:
    req = db.query(Requirement).filter(Requirement.id == requirement_id).first()
    if not req:
        logger.error("Requirement %s not found for parse", requirement_id)
        return
    req.parse_status = "parsing"
    req.parse_error = None
    req.updated_at = datetime.utcnow()
    db.commit()

    try:
        abs_path = PROJECT_ROOT / req.file_path
        raw_text = _parser.extract_text(str(abs_path), req.file_type)
        req.raw_text = raw_text
        req.token_estimate = _estimate_tokens(raw_text)
        chunks = split_text_chunks(raw_text, req.file_type)
        req.chunk_count = len(chunks)

        parsed_chunks: list[dict] = []
        errors: list[str] = []
        for i, chunk in enumerate(chunks):
            try:
                parsed_chunks.append(parse_requirement_json(chunk))
            except Exception as e:
                errors.append(f"chunk {i + 1}: {e}")
                logger.warning("Parse chunk %s failed: %s", i + 1, e)

        if not parsed_chunks:
            raise RuntimeError(errors[0] if errors else "No chunks parsed successfully")

        merged = assign_feature_ids(merge_parsed_chunks(parsed_chunks))
        req.parsed_content = merged
        if merged.get("title"):
            req.title = merged["title"][:200]
        req.parse_status = "pending_review"
        if errors:
            req.parse_error = "; ".join(errors)
        logger.info(
            "Parsed requirement_id=%s chunks=%s duration_estimate_tokens=%s",
            requirement_id,
            req.chunk_count,
            req.token_estimate,
        )
    except Exception as e:
        req.parse_status = "failed"
        req.parse_error = str(e)
        logger.exception("Parse failed for requirement %s", requirement_id)
    finally:
        req.updated_at = datetime.utcnow()
        db.commit()


def run_parse_background(requirement_id: int) -> None:
    db = SessionLocal()
    try:
        run_parse(requirement_id, db)
    finally:
        db.close()


def compact_parsed_for_generation(
    parsed: dict,
    module_name: Optional[str] = None,
    feature_id: Optional[str] = None,
    max_features: int = MAX_FEATURES_IN_BATCH,
) -> dict:
    """Shrink parsed_content for a single batch AI call."""
    modules_out = []
    count = 0
    for mod in parsed.get("modules") or []:
        if module_name and mod.get("name") != module_name:
            continue
        feats_out = []
        for feat in mod.get("features") or []:
            if feature_id and feat.get("id") != feature_id:
                continue
            feats_out.append(
                {
                    "id": feat.get("id"),
                    "name": feat.get("name"),
                    "description": feat.get("description"),
                    "acceptance_criteria": feat.get("acceptance_criteria") or [],
                }
            )
            count += 1
            if count >= max_features:
                break
        if feats_out:
            modules_out.append({"name": mod.get("name"), "features": feats_out})
        if count >= max_features:
            break
    return {"title": parsed.get("title"), "modules": modules_out}


def resolve_feature_ref(
    parsed: dict,
    raw_case: dict,
    module_name: Optional[str] = None,
) -> Optional[str]:
    explicit = raw_case.get("feature_ref")
    if explicit:
        return str(explicit)
    feat_name = raw_case.get("feature_name") or raw_case.get("feature")
    mod_name = raw_case.get("module_name") or module_name
    for mod in parsed.get("modules") or []:
        if mod_name and mod.get("name") != mod_name:
            continue
        for feat in mod.get("features") or []:
            if feat_name and feat.get("name") == feat_name:
                return feat.get("id")
    return None


def iter_features(parsed: dict, module_name: Optional[str] = None, feature_id: Optional[str] = None):
    for mod in parsed.get("modules") or []:
        if module_name and mod.get("name") != module_name:
            continue
        for feat in mod.get("features") or []:
            if feature_id and feat.get("id") != feature_id:
                continue
            yield mod, feat


def _persist_cases(
    db: Session,
    req: Requirement,
    raw_cases: list[dict],
    module_name: Optional[str] = None,
) -> tuple[list[int], int]:
    created_ids: list[int] = []
    skipped = 0
    for raw in dedupe_cases(raw_cases):
        fref = resolve_feature_ref(req.parsed_content, raw, module_name)
        case_data = normalize_case_payload(
            raw, requirement_id=req.id, feature_ref=fref
        )
        existing = (
            db.query(TestCase)
            .filter(
                TestCase.requirement_id == req.id,
                TestCase.title == case_data["title"],
            )
            .first()
        )
        if existing:
            skipped += 1
            continue
        row = TestCase(**case_data)
        db.add(row)
        db.flush()
        created_ids.append(row.id)
    return created_ids, skipped


def generate_cases_for_requirement(
    db: Session,
    requirement_id: int,
    module_name: Optional[str] = None,
    feature_id: Optional[str] = None,
    max_cases_per_feature: int = DEFAULT_MAX_CASES_PER_FEATURE,
    max_cases: Optional[int] = None,
) -> dict:
    req = db.query(Requirement).filter(Requirement.id == requirement_id).first()
    if not req:
        raise ValueError(f"Requirement {requirement_id} not found")
    if req.parse_status != "parsed":
        raise ValueError("Requirement must be confirmed (parse_status=parsed) before generating cases")
    if not req.parsed_content:
        raise ValueError("No parsed content available")

    features = list(iter_features(req.parsed_content, module_name, feature_id))
    if not features:
        return {
            "created_ids": [],
            "created_count": 0,
            "skipped_duplicates": 0,
            "mode": "none",
        }

    total_cap = max_cases if max_cases is not None else DEFAULT_BATCH_MAX_CASES

    # 单功能点：逐条调用；整份需求：一次批量调用（显著更快）
    use_batch = feature_id is None and len(features) > 1

    if use_batch:
        compact = compact_parsed_for_generation(
            req.parsed_content, module_name, feature_id
        )
        logger.info(
            "Batch generate cases requirement_id=%s features=%s max=%s",
            requirement_id,
            sum(len(m.get("features") or []) for m in compact.get("modules") or []),
            total_cap,
        )
        raw_cases = generate_cases_batch_json(compact, max_cases=total_cap)
        created_ids, skipped = _persist_cases(db, req, raw_cases, module_name)
        db.commit()
        return {
            "created_ids": created_ids,
            "created_count": len(created_ids),
            "skipped_duplicates": skipped,
            "mode": "batch",
        }

    created_ids: list[int] = []
    skipped = 0
    per_feat = min(max_cases_per_feature, 5)
    for mod, feat in features:
        feature_payload = {"module": mod.get("name"), "feature": feat}
        try:
            raw_cases = generate_cases_json(feature_payload, max_cases=per_feat)
        except Exception as e:
            logger.error("Generate cases for %s failed: %s", feat.get("id"), e)
            continue
        ids, sk = _persist_cases(
            db,
            req,
            [
                {**c, "feature_ref": feat.get("id")}
                for c in raw_cases
            ],
            mod.get("name"),
        )
        created_ids.extend(ids)
        skipped += sk
    db.commit()
    return {
        "created_ids": created_ids,
        "created_count": len(created_ids),
        "skipped_duplicates": skipped,
        "mode": "per_feature",
    }


def compute_coverage(db: Session, requirement_id: int) -> dict:
    req = db.query(Requirement).filter(Requirement.id == requirement_id).first()
    if not req:
        raise ValueError(f"Requirement {requirement_id} not found")
    all_features: list[dict] = []
    for mod in (req.parsed_content or {}).get("modules") or []:
        for feat in mod.get("features") or []:
            all_features.append(
                {
                    "id": feat.get("id"),
                    "name": feat.get("name"),
                    "module": mod.get("name"),
                }
            )
    covered_refs = {
        r[0]
        for r in db.query(TestCase.feature_ref)
        .filter(TestCase.requirement_id == requirement_id, TestCase.feature_ref.isnot(None))
        .distinct()
        .all()
        if r[0]
    }
    uncovered = [f for f in all_features if f.get("id") not in covered_refs]
    case_total = (
        db.query(TestCase).filter(TestCase.requirement_id == requirement_id).count()
    )
    return {
        "requirement_id": requirement_id,
        "feature_total": len(all_features),
        "feature_covered": len(all_features) - len(uncovered),
        "case_total": case_total,
        "uncovered_features": uncovered,
    }


def generate_script_for_case(case: TestCase) -> str:
    nl = case.nl_description or case.description or case.title
    test_type = "playwright" if case.test_type == "ui" else "api"
    return generate_test_code(nl, test_type)
