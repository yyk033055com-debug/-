from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.database import ApiTestExecution, get_db
from app.services.deepseek_service import generate_test_code
from app.services.executor import run_pytest

router = APIRouter(prefix="/api", tags=["api_test"])


class GenerateRequest(BaseModel):
    input_text: str


class ExecuteRequest(BaseModel):
    code: str
    input_text: str = ""


@router.post("/generate")
def generate_api_test(request: GenerateRequest):
    try:
        code = generate_test_code(request.input_text, "api")
        return {"code": code}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/execute")
def execute_api_test(request: ExecuteRequest, db: Session = Depends(get_db)):
    try:
        status, log = run_pytest(request.code)
        execution = ApiTestExecution(
            input_text=request.input_text or "(execute only)",
            generated_code=request.code,
            execution_result=log,
            status=status,
        )
        db.add(execution)
        db.commit()
        db.refresh(execution)
        return {
            "status": status,
            "log": log,
            "execution_id": execution.id,
        }
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))
