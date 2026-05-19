from dotenv import load_dotenv
import os

# 加载 .env 文件
load_dotenv()

# 读取 API Key
DEEPSEEK_API_KEY = os.getenv("DEEPSEEK_API_KEY")

from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from app.api import api_test, bugs, placeholder, requirements, test_cases, ui_test
from app.database import Base, engine

BASE_DIR = Path(__file__).resolve().parent.parent
STATIC_DIR = BASE_DIR / "static"
INDEX_HTML = STATIC_DIR / "index.html"

app = FastAPI(title="AI Test Pilot")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(api_test.router)
app.include_router(ui_test.router)
app.include_router(bugs.router)
app.include_router(placeholder.router)
app.include_router(requirements.router)
app.include_router(test_cases.router)


@app.on_event("startup")
def on_startup() -> None:
    STATIC_DIR.mkdir(parents=True, exist_ok=True)
    (STATIC_DIR / "screenshots").mkdir(parents=True, exist_ok=True)
    (STATIC_DIR / "requirements").mkdir(parents=True, exist_ok=True)
    Base.metadata.create_all(bind=engine)


@app.get("/")
def read_root():
    if INDEX_HTML.is_file():
        return FileResponse(INDEX_HTML)
    raise HTTPException(status_code=404, detail="index.html not found")


app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")
