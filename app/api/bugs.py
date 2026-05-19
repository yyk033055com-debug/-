from datetime import datetime
from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.database import Bug, get_db
from app.services.deepseek_service import analyze_bug_from_log

router = APIRouter(prefix="/api", tags=["bugs"])


class BugCreate(BaseModel):
    title: str = Field(..., min_length=1, max_length=200)
    description: Optional[str] = None
    severity: str = Field(default="medium", pattern="^(?i)(low|medium|high)$")
    status: str = Field(default="open")
    related_test_type: Optional[str] = None
    related_test_id: Optional[int] = None
    ai_suggestion: Optional[str] = None


class BugUpdate(BaseModel):
    title: Optional[str] = Field(None, min_length=1, max_length=200)
    description: Optional[str] = None
    severity: Optional[str] = Field(None, pattern="^(?i)(low|medium|high)$")
    status: Optional[str] = None
    related_test_type: Optional[str] = None
    related_test_id: Optional[int] = None
    ai_suggestion: Optional[str] = None


class BugAnalyzeRequest(BaseModel):
    failure_log: str = Field(..., min_length=1)


class BugAnalyzeResponse(BaseModel):
    title: str
    description: str


class BugResponse(BaseModel):
    id: int
    title: str
    description: Optional[str]
    severity: str
    status: str
    related_test_type: Optional[str]
    related_test_id: Optional[int]
    ai_suggestion: Optional[str]
    created_at: datetime
    updated_at: datetime

    class Config:
        from_attributes = True


def _bug_to_dict(bug: Bug) -> dict:
    return {
        "id": bug.id,
        "title": bug.title,
        "description": bug.description,
        "severity": bug.severity,
        "status": bug.status,
        "related_test_type": bug.related_test_type,
        "related_test_id": bug.related_test_id,
        "ai_suggestion": bug.ai_suggestion,
        "created_at": bug.created_at,
        "updated_at": bug.updated_at,
    }


def _get_bug_or_404(bug_id: int, db: Session) -> Bug:
    bug = db.query(Bug).filter(Bug.id == bug_id).first()
    if not bug:
        raise HTTPException(status_code=404, detail=f"Bug {bug_id} not found")
    return bug


@router.get("/bugs", response_model=List[BugResponse])
def list_bugs(db: Session = Depends(get_db)):
    bugs = db.query(Bug).order_by(Bug.created_at.desc()).all()
    return [_bug_to_dict(b) for b in bugs]


@router.post("/bugs", response_model=BugResponse, status_code=201)
def create_bug(request: BugCreate, db: Session = Depends(get_db)):
    bug = Bug(
        title=request.title,
        description=request.description,
        severity=request.severity.lower(),
        status=request.status,
        related_test_type=request.related_test_type,
        related_test_id=request.related_test_id,
        ai_suggestion=request.ai_suggestion,
    )
    db.add(bug)
    db.commit()
    db.refresh(bug)
    return _bug_to_dict(bug)


@router.put("/bugs/{bug_id}", response_model=BugResponse)
def update_bug(bug_id: int, request: BugUpdate, db: Session = Depends(get_db)):
    bug = _get_bug_or_404(bug_id, db)
    updates = request.model_dump(exclude_unset=True)
    if "severity" in updates and updates["severity"]:
        updates["severity"] = updates["severity"].lower()
    for key, value in updates.items():
        setattr(bug, key, value)
    bug.updated_at = datetime.utcnow()
    db.commit()
    db.refresh(bug)
    return _bug_to_dict(bug)


@router.delete("/bugs/{bug_id}", status_code=204)
def delete_bug(bug_id: int, db: Session = Depends(get_db)):
    bug = _get_bug_or_404(bug_id, db)
    db.delete(bug)
    db.commit()
    return None


@router.post("/bugs/analyze", response_model=BugAnalyzeResponse)
def analyze_bug(request: BugAnalyzeRequest):
    try:
        result = analyze_bug_from_log(request.failure_log)
        return BugAnalyzeResponse(**result)
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))
