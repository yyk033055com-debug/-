import json
import os
import shutil
import uuid
from datetime import datetime
from typing import Any, List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.database import ApiTestExecution, CaseVersion, TestCase, UiTestExecution, get_db
from app.services.case_library_service import (
    VALID_CASE_STATUSES,
    VALID_PRIORITIES,
    VALID_TEST_TYPES,
    case_to_snapshot,
    generate_script_for_case,
    normalize_case_payload,
    snapshot_version,
)
from app.services.deepseek_service import optimize_case_json, review_case_json
from app.services.executor import run_playwright, run_pytest

router = APIRouter(prefix="/api/test-cases", tags=["test_cases"])

PROJECT_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
SCREENSHOTS_DIR = os.path.join(PROJECT_ROOT, "static", "screenshots")


class TestCaseCreate(BaseModel):
    title: str = Field(..., min_length=1, max_length=200)
    description: Optional[str] = None
    test_type: str = Field(default="api")
    priority: str = Field(default="medium")
    preconditions: Optional[str] = None
    steps: Optional[list[dict[str, Any]]] = None
    expected_result: Optional[str] = None
    tags: Optional[list[str]] = None
    status: str = Field(default="draft")
    nl_description: Optional[str] = None
    requirement_id: Optional[int] = None
    feature_ref: Optional[str] = None
    created_by: Optional[str] = None


class TestCaseUpdate(BaseModel):
    title: Optional[str] = Field(None, min_length=1, max_length=200)
    description: Optional[str] = None
    test_type: Optional[str] = None
    priority: Optional[str] = None
    preconditions: Optional[str] = None
    steps: Optional[list[dict[str, Any]]] = None
    expected_result: Optional[str] = None
    tags: Optional[list[str]] = None
    status: Optional[str] = None
    nl_description: Optional[str] = None
    feature_ref: Optional[str] = None
    change_log: Optional[str] = None


class BatchRequest(BaseModel):
    action: str = Field(..., pattern="^(create|delete|update_status)$")
    ids: Optional[list[int]] = None
    status: Optional[str] = None
    cases: Optional[list[dict[str, Any]]] = None


def _persist_screenshot(temp_path: str) -> str:
    if not temp_path or not os.path.isfile(temp_path):
        return ""
    os.makedirs(SCREENSHOTS_DIR, exist_ok=True)
    name = f"run_{uuid.uuid4().hex}.png"
    dest = os.path.join(SCREENSHOTS_DIR, name)
    shutil.copy2(temp_path, dest)
    return f"/static/screenshots/{name}"


def _case_to_dict(case: TestCase) -> dict:
    return {
        "id": case.id,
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
        "last_generated_code": case.last_generated_code,
        "last_execution_type": case.last_execution_type,
        "last_execution_id": case.last_execution_id,
        "version": case.version,
        "review_score": case.review_score,
        "review_suggestions": case.review_suggestions,
        "created_by": case.created_by,
        "created_at": case.created_at,
        "updated_at": case.updated_at,
    }


def _get_case_or_404(case_id: int, db: Session) -> TestCase:
    case = db.query(TestCase).filter(TestCase.id == case_id).first()
    if not case:
        raise HTTPException(status_code=404, detail=f"Test case {case_id} not found")
    return case


def _validate_enums(test_type: Optional[str], priority: Optional[str], status: Optional[str]) -> None:
    if test_type and test_type.lower() not in VALID_TEST_TYPES:
        raise HTTPException(status_code=400, detail=f"Invalid test_type: {test_type}")
    if priority and priority.lower() not in VALID_PRIORITIES:
        raise HTTPException(status_code=400, detail=f"Invalid priority: {priority}")
    if status and status.lower() not in VALID_CASE_STATUSES:
        raise HTTPException(status_code=400, detail=f"Invalid status: {status}")


@router.get("")
def list_test_cases(
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    test_type: Optional[str] = None,
    status: Optional[str] = None,
    requirement_id: Optional[int] = None,
    q: Optional[str] = None,
    db: Session = Depends(get_db),
):
    query = db.query(TestCase)
    if test_type:
        query = query.filter(TestCase.test_type == test_type.lower())
    if status:
        query = query.filter(TestCase.status == status.lower())
    if requirement_id is not None:
        query = query.filter(TestCase.requirement_id == requirement_id)
    if q:
        like = f"%{q}%"
        query = query.filter(
            (TestCase.title.ilike(like)) | (TestCase.nl_description.ilike(like))
        )
    total = query.count()
    rows = (
        query.order_by(TestCase.updated_at.desc())
        .offset((page - 1) * page_size)
        .limit(page_size)
        .all()
    )
    return {
        "total": total,
        "page": page,
        "page_size": page_size,
        "items": [_case_to_dict(c) for c in rows],
    }


@router.post("", status_code=201)
def create_test_case(request: TestCaseCreate, db: Session = Depends(get_db)):
    _validate_enums(request.test_type, request.priority, request.status)
    payload = normalize_case_payload(request.model_dump(), requirement_id=request.requirement_id)
    payload["status"] = request.status.lower()
    payload["created_by"] = request.created_by
    if request.feature_ref:
        payload["feature_ref"] = request.feature_ref
    case = TestCase(**payload)
    db.add(case)
    db.commit()
    db.refresh(case)
    return _case_to_dict(case)


@router.get("/export")
def export_test_cases(
    format: str = Query("json"),
    requirement_id: Optional[int] = None,
    db: Session = Depends(get_db),
):
    if format != "json":
        raise HTTPException(status_code=400, detail="Only format=json is supported in MVP")
    query = db.query(TestCase)
    if requirement_id is not None:
        query = query.filter(TestCase.requirement_id == requirement_id)
    cases = query.order_by(TestCase.id).all()
    return {"cases": [_case_to_dict(c) for c in cases]}


@router.post("/import")
def import_test_cases(body: dict, db: Session = Depends(get_db)):
    items = body.get("cases") or []
    created = []
    for raw in items:
        payload = normalize_case_payload(raw, requirement_id=raw.get("requirement_id"))
        if raw.get("status"):
            payload["status"] = raw["status"]
        case = TestCase(**payload)
        db.add(case)
        db.flush()
        created.append(case.id)
    db.commit()
    return {"imported_count": len(created), "ids": created}


@router.post("/batch")
def batch_test_cases(request: BatchRequest, db: Session = Depends(get_db)):
    if request.action == "delete":
        if not request.ids:
            raise HTTPException(status_code=400, detail="ids required for delete")
        db.query(TestCase).filter(TestCase.id.in_(request.ids)).delete(
            synchronize_session=False
        )
        db.commit()
        return {"deleted": len(request.ids)}
    if request.action == "update_status":
        if not request.ids or not request.status:
            raise HTTPException(status_code=400, detail="ids and status required")
        _validate_enums(None, None, request.status)
        db.query(TestCase).filter(TestCase.id.in_(request.ids)).update(
            {"status": request.status.lower(), "updated_at": datetime.utcnow()},
            synchronize_session=False,
        )
        db.commit()
        return {"updated": len(request.ids)}
    if request.action == "create":
        ids = []
        for raw in request.cases or []:
            payload = normalize_case_payload(raw)
            case = TestCase(**payload)
            db.add(case)
            db.flush()
            ids.append(case.id)
        db.commit()
        return {"created_ids": ids}
    raise HTTPException(status_code=400, detail="Unknown action")


@router.get("/{case_id}")
def get_test_case(case_id: int, db: Session = Depends(get_db)):
    return _case_to_dict(_get_case_or_404(case_id, db))


@router.put("/{case_id}")
def update_test_case(case_id: int, request: TestCaseUpdate, db: Session = Depends(get_db)):
    case = _get_case_or_404(case_id, db)
    updates = request.model_dump(exclude_unset=True)
    change_log = updates.pop("change_log", None)
    _validate_enums(updates.get("test_type"), updates.get("priority"), updates.get("status"))
    snapshot_version(db, case, change_log or f"Update before v{case.version + 1}")
    for key, value in updates.items():
        if key in ("test_type", "priority", "status") and value:
            value = value.lower()
        setattr(case, key, value)
    case.version += 1
    case.updated_at = datetime.utcnow()
    db.commit()
    db.refresh(case)
    return _case_to_dict(case)


@router.delete("/{case_id}", status_code=204)
def delete_test_case(case_id: int, db: Session = Depends(get_db)):
    case = _get_case_or_404(case_id, db)
    db.delete(case)
    db.commit()
    return None


@router.get("/{case_id}/versions")
def list_versions(case_id: int, db: Session = Depends(get_db)):
    _get_case_or_404(case_id, db)
    versions = (
        db.query(CaseVersion)
        .filter(CaseVersion.case_id == case_id)
        .order_by(CaseVersion.version.desc())
        .all()
    )
    return [
        {
            "id": v.id,
            "case_id": v.case_id,
            "version": v.version,
            "content_snapshot": v.content_snapshot,
            "change_log": v.change_log,
            "created_at": v.created_at,
        }
        for v in versions
    ]


@router.post("/{case_id}/restore/{version}")
def restore_version(case_id: int, version: int, db: Session = Depends(get_db)):
    case = _get_case_or_404(case_id, db)
    row = (
        db.query(CaseVersion)
        .filter(CaseVersion.case_id == case_id, CaseVersion.version == version)
        .first()
    )
    if not row:
        raise HTTPException(status_code=404, detail=f"Version {version} not found")
    snapshot_version(db, case, f"Restore from version {version}")
    snap = row.content_snapshot
    for field in (
        "title",
        "description",
        "test_type",
        "priority",
        "preconditions",
        "steps",
        "expected_result",
        "tags",
        "status",
        "nl_description",
        "feature_ref",
    ):
        if field in snap:
            setattr(case, field, snap[field])
    case.version += 1
    case.updated_at = datetime.utcnow()
    db.commit()
    db.refresh(case)
    return _case_to_dict(case)


@router.post("/{case_id}/generate-script")
def generate_script(case_id: int, db: Session = Depends(get_db)):
    case = _get_case_or_404(case_id, db)
    nl = case.nl_description or case.description or case.title
    if not nl:
        raise HTTPException(status_code=400, detail="Case has no nl_description")
    try:
        code = generate_script_for_case(case)
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))
    case.last_generated_code = code
    case.updated_at = datetime.utcnow()
    db.commit()
    return {"case_id": case.id, "code": code}


@router.post("/{case_id}/execute")
def execute_test_case(case_id: int, db: Session = Depends(get_db)):
    case = _get_case_or_404(case_id, db)
    code = case.last_generated_code
    if not code:
        raise HTTPException(status_code=400, detail="Generate script first")
    input_text = case.nl_description or case.title
    try:
        if case.test_type == "ui":
            status, log, screenshot_path = run_playwright(code)
            screenshot_url = _persist_screenshot(screenshot_path)
            if screenshot_path and os.path.isfile(screenshot_path):
                try:
                    os.unlink(screenshot_path)
                except OSError:
                    pass
            execution = UiTestExecution(
                input_text=input_text,
                generated_code=code,
                execution_log=log,
                status=status,
                screenshot_path=screenshot_url.lstrip("/") if screenshot_url else None,
            )
            db.add(execution)
            db.flush()
            case.last_execution_type = "ui"
            case.last_execution_id = execution.id
            db.commit()
            db.refresh(execution)
            return {
                "status": status,
                "log": log,
                "screenshot_url": screenshot_url or None,
                "execution_id": execution.id,
                "case_id": case.id,
            }

        status, log = run_pytest(code)
        execution = ApiTestExecution(
            input_text=input_text,
            generated_code=code,
            execution_result=log,
            status=status,
        )
        db.add(execution)
        db.flush()
        case.last_execution_type = "api"
        case.last_execution_id = execution.id
        case.updated_at = datetime.utcnow()
        db.commit()
        db.refresh(execution)
        return {
            "status": status,
            "log": log,
            "execution_id": execution.id,
            "case_id": case.id,
        }
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/{case_id}/review")
def review_test_case(case_id: int, db: Session = Depends(get_db)):
    case = _get_case_or_404(case_id, db)
    try:
        result = review_case_json(_case_to_dict(case))
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))
    case.review_score = result["score"]
    case.review_suggestions = result["suggestions"]
    case.updated_at = datetime.utcnow()
    db.commit()
    return {"case_id": case.id, **result}


@router.post("/{case_id}/optimize")
def optimize_test_case(case_id: int, db: Session = Depends(get_db)):
    case = _get_case_or_404(case_id, db)
    try:
        result = optimize_case_json(_case_to_dict(case))
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))
    return {"case_id": case.id, **result}
