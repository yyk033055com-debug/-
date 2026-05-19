import os
from datetime import datetime

from sqlalchemy import create_engine, Column, Integer, String, Text, DateTime, JSON
from sqlalchemy.ext.declarative import declarative_base
from sqlalchemy.orm import sessionmaker

SQLALCHEMY_DATABASE_URL = "sqlite:///./test_pilot.db"

engine = create_engine(
    SQLALCHEMY_DATABASE_URL,
    connect_args={"check_same_thread": False},
)
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)

Base = declarative_base()


class ApiTestExecution(Base):
    __tablename__ = "api_test_executions"

    id = Column(Integer, primary_key=True, index=True, autoincrement=True)
    input_text = Column(Text, nullable=False)
    generated_code = Column(Text, nullable=True)
    execution_result = Column(Text, nullable=True)
    status = Column(String(50), nullable=False, default="pending")
    created_at = Column(DateTime, default=datetime.utcnow)
    ai_analysis = Column(Text, nullable=True)

    def __repr__(self):
        return f"<ApiTestExecution(id={self.id}, status={self.status})>"


class UiTestExecution(Base):
    __tablename__ = "ui_test_executions"

    id = Column(Integer, primary_key=True, index=True, autoincrement=True)
    input_text = Column(Text, nullable=False)
    generated_code = Column(Text, nullable=True)
    screenshot_path = Column(String(500), nullable=True)
    execution_log = Column(Text, nullable=True)
    status = Column(String(50), nullable=False, default="pending")
    created_at = Column(DateTime, default=datetime.utcnow)

    def __repr__(self):
        return f"<UiTestExecution(id={self.id}, status={self.status})>"


class Bug(Base):
    __tablename__ = "bugs"

    id = Column(Integer, primary_key=True, index=True, autoincrement=True)
    title = Column(String(200), nullable=False)
    description = Column(Text, nullable=True)
    severity = Column(String(20), nullable=False, default="medium")
    status = Column(String(50), nullable=False, default="open")
    related_test_type = Column(String(50), nullable=True)
    related_test_id = Column(Integer, nullable=True)
    ai_suggestion = Column(Text, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    def __repr__(self):
        return f"<Bug(id={self.id}, title={self.title})>"


class Requirement(Base):
    __tablename__ = "requirements"

    id = Column(Integer, primary_key=True, index=True, autoincrement=True)
    title = Column(String(200), nullable=True)
    file_path = Column(String(500), nullable=False)
    file_type = Column(String(20), nullable=False)
    raw_text = Column(Text, nullable=True)
    parsed_content = Column(JSON, nullable=True)
    parse_status = Column(String(20), nullable=False, default="uploaded")
    parse_error = Column(Text, nullable=True)
    chunk_count = Column(Integer, nullable=False, default=0)
    token_estimate = Column(Integer, nullable=False, default=0)
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    def __repr__(self):
        return f"<Requirement(id={self.id}, parse_status={self.parse_status})>"


class TestCase(Base):
    __tablename__ = "test_cases"

    id = Column(Integer, primary_key=True, index=True, autoincrement=True)
    title = Column(String(200), nullable=False)
    description = Column(Text, nullable=True)
    test_type = Column(String(20), nullable=False, default="api")
    priority = Column(String(10), nullable=False, default="medium")
    preconditions = Column(Text, nullable=True)
    steps = Column(JSON, nullable=True)
    expected_result = Column(Text, nullable=True)
    tags = Column(JSON, nullable=True)
    status = Column(String(20), nullable=False, default="draft")
    source_type = Column(String(20), nullable=False, default="manual")
    nl_description = Column(Text, nullable=True)
    requirement_id = Column(Integer, nullable=True, index=True)
    feature_ref = Column(String(100), nullable=True, index=True)
    last_generated_code = Column(Text, nullable=True)
    last_execution_type = Column(String(20), nullable=True)
    last_execution_id = Column(Integer, nullable=True)
    version = Column(Integer, nullable=False, default=1)
    review_score = Column(Integer, nullable=True)
    review_suggestions = Column(Text, nullable=True)
    created_by = Column(String(100), nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    def __repr__(self):
        return f"<TestCase(id={self.id}, title={self.title})>"


class CaseVersion(Base):
    __tablename__ = "case_versions"

    id = Column(Integer, primary_key=True, index=True, autoincrement=True)
    case_id = Column(Integer, nullable=False, index=True)
    version = Column(Integer, nullable=False)
    content_snapshot = Column(JSON, nullable=False)
    change_log = Column(Text, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow)

    def __repr__(self):
        return f"<CaseVersion(case_id={self.case_id}, version={self.version})>"


def get_db():
    """FastAPI dependency that provides a database session."""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
