import os
import shutil
import uuid

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.database import UiTestExecution, get_db
from app.services.deepseek_service import generate_test_code
from app.services.executor import run_playwright

router = APIRouter(prefix="/api/ui", tags=["ui_test"])

PROJECT_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
SCREENSHOTS_DIR = os.path.join(PROJECT_ROOT, "static", "screenshots")


class GenerateRequest(BaseModel):
    input_text: str


class ExecuteRequest(BaseModel):
    code: str
    input_text: str = ""


def _persist_screenshot(temp_path: str) -> str:
    """Copy temp screenshot into static/screenshots and return URL path."""
    if not temp_path or not os.path.isfile(temp_path):
        return ""
    os.makedirs(SCREENSHOTS_DIR, exist_ok=True)
    name = f"run_{uuid.uuid4().hex}.png"
    dest = os.path.join(SCREENSHOTS_DIR, name)
    shutil.copy2(temp_path, dest)
    return f"/static/screenshots/{name}"


@router.post("/generate")
def generate_ui_test(request: GenerateRequest):
    try:
        code = generate_test_code(request.input_text, "playwright")
        return {"code": code}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/execute")
def execute_ui_test(request: ExecuteRequest, db: Session = Depends(get_db)):
    try:
        status, log, screenshot_path = run_playwright(request.code)
        screenshot_url = _persist_screenshot(screenshot_path)
        if screenshot_path and os.path.isfile(screenshot_path):
            try:
                os.unlink(screenshot_path)
            except OSError:
                pass

        execution = UiTestExecution(
            input_text=request.input_text or "(execute only)",
            generated_code=request.code,
            execution_log=log,
            status=status,
            screenshot_path=screenshot_url.lstrip("/") if screenshot_url else None,
        )
        db.add(execution)
        db.commit()
        db.refresh(execution)

        return {
            "status": status,
            "log": log,
            "screenshot_url": screenshot_url or None,
            "execution_id": execution.id,
        }
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))
