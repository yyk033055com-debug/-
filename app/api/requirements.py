from datetime import datetime
from typing import Any, Optional

from fastapi import APIRouter, BackgroundTasks, Depends, File, HTTPException, Query, UploadFile
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.database import Requirement, get_db
from app.services.case_library_service import (
    assign_feature_ids,
    compute_coverage,
    create_requirement_from_upload,
    generate_cases_for_requirement,
    run_parse_background,
)

router = APIRouter(prefix="/api/requirements", tags=["requirements"])


class ParsedContentUpdate(BaseModel):
    parsed_content: dict[str, Any]


class GenerateCasesBody(BaseModel):
    max_cases: int = Field(
        default=12,
        ge=1,
        le=30,
        description="批量模式下最多生成用例总数；单功能模式下为每功能上限",
    )
    max_cases_per_feature: Optional[int] = Field(
        default=None,
        ge=1,
        le=10,
        description="仅单功能逐条生成时生效，默认 5",
    )


def _req_to_dict(req: Requirement, include_parsed: bool = True) -> dict:
    data = {
        "id": req.id,
        "title": req.title,
        "file_path": req.file_path,
        "file_type": req.file_type,
        "parse_status": req.parse_status,
        "parse_error": req.parse_error,
        "chunk_count": req.chunk_count,
        "token_estimate": req.token_estimate,
        "created_at": req.created_at,
        "updated_at": req.updated_at,
    }
    if include_parsed:
        data["parsed_content"] = req.parsed_content
        if req.parse_status not in ("parsed", "pending_review"):
            data.pop("parsed_content", None)
    return data


def _get_requirement_or_404(req_id: int, db: Session) -> Requirement:
    req = db.query(Requirement).filter(Requirement.id == req_id).first()
    if not req:
        raise HTTPException(status_code=404, detail=f"Requirement {req_id} not found")
    return req


@router.post("/upload", status_code=201)
async def upload_requirement(
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
):
    if not file.filename:
        raise HTTPException(status_code=400, detail="Filename is required")
    content = await file.read()
    try:
        req = create_requirement_from_upload(db, file.filename, content)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    return {"requirement_id": req.id, **_req_to_dict(req, include_parsed=False)}


@router.get("")
def list_requirements(
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    db: Session = Depends(get_db),
):
    q = db.query(Requirement).order_by(Requirement.created_at.desc())
    total = q.count()
    rows = q.offset((page - 1) * page_size).limit(page_size).all()
    return {
        "total": total,
        "page": page,
        "page_size": page_size,
        "items": [_req_to_dict(r, include_parsed=False) for r in rows],
    }


@router.get("/{req_id}")
def get_requirement(req_id: int, db: Session = Depends(get_db)):
    req = _get_requirement_or_404(req_id, db)
    return _req_to_dict(req)


@router.post("/{req_id}/parse", status_code=202)
def trigger_parse(
    req_id: int,
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db),
):
    req = _get_requirement_or_404(req_id, db)
    if req.parse_status == "parsing":
        raise HTTPException(status_code=409, detail="Parse already in progress")
    req.parse_status = "parsing"
    req.updated_at = datetime.utcnow()
    db.commit()
    background_tasks.add_task(run_parse_background, req_id)
    return {"message": "Parse started", "requirement_id": req_id}


@router.get("/{req_id}/parse-status")
def parse_status(req_id: int, db: Session = Depends(get_db)):
    req = _get_requirement_or_404(req_id, db)
    return {
        "requirement_id": req.id,
        "parse_status": req.parse_status,
        "chunk_count": req.chunk_count,
        "parse_error": req.parse_error,
        "token_estimate": req.token_estimate,
    }


@router.put("/{req_id}/parsed-content")
def update_parsed_content(
    req_id: int,
    body: ParsedContentUpdate,
    db: Session = Depends(get_db),
):
    req = _get_requirement_or_404(req_id, db)
    req.parsed_content = body.parsed_content
    if body.parsed_content.get("title"):
        req.title = str(body.parsed_content["title"])[:200]
    req.updated_at = datetime.utcnow()
    db.commit()
    db.refresh(req)
    return _req_to_dict(req)


@router.post("/{req_id}/confirm")
def confirm_requirement(req_id: int, db: Session = Depends(get_db)):
    req = _get_requirement_or_404(req_id, db)
    if req.parse_status not in ("pending_review", "parsed"):
        raise HTTPException(
            status_code=400,
            detail="Requirement must be pending_review or parsed to confirm",
        )
    if not req.parsed_content:
        raise HTTPException(status_code=400, detail="No parsed content to confirm")
    req.parsed_content = assign_feature_ids(req.parsed_content)
    req.parse_status = "parsed"
    req.updated_at = datetime.utcnow()
    db.commit()
    db.refresh(req)
    return _req_to_dict(req)


@router.post("/{req_id}/generate-cases")
def generate_cases(
    req_id: int,
    module: Optional[str] = Query(None),
    feature_id: Optional[str] = Query(None),
    body: Optional[GenerateCasesBody] = None,
    db: Session = Depends(get_db),
):
    _get_requirement_or_404(req_id, db)
    max_total = body.max_cases if body else 12
    per_feature = body.max_cases_per_feature if body else None
    try:
        result = generate_cases_for_requirement(
            db,
            req_id,
            module_name=module,
            feature_id=feature_id,
            max_cases=max_total,
            max_cases_per_feature=per_feature or 5,
        )
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))
    return result


@router.get("/{req_id}/coverage")
def requirement_coverage(req_id: int, db: Session = Depends(get_db)):
    try:
        return compute_coverage(db, req_id)
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))
