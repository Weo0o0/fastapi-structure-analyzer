"""🛡️ 진단 · 🔐 API심층(인증·인가, 계약서, DB, 외부·테스트) · 🕰️ Alembic"""
from __future__ import annotations

from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends

import alembic_tracker
import audit_engine
import auth_matrix
import contract_engine
import db_diff
import envflow_engine
import loglevel_engine
import outbound_coverage
import testmap_engine

from ..deps import get_root

router = APIRouter(prefix="/api", tags=["심층 분석·진단"])


@router.get("/audit", summary="보안·설계·N+1 진단")
def audit(root: Path = Depends(get_root)) -> Any:
    return audit_engine.run_audit(root)


@router.get("/auth_matrix", summary="인증·인가 매트릭스 (401/403)")
def auth(root: Path = Depends(get_root)) -> Any:
    return auth_matrix.analyze_auth_matrix(root)


@router.get("/contracts", summary="미들웨어 파이프라인 + API 계약서(상태코드)")
def contracts(root: Path = Depends(get_root)) -> Any:
    return contract_engine.analyze_contracts_and_pipeline(root)


@router.get("/db_overview", summary="SQLite 실제 데이터 미리보기")
def db_overview(root: Path = Depends(get_root)) -> Any:
    return db_diff.inspect_db_overview(root)


@router.get("/outbound", summary="외부 호출·파일 업로드·테스트 커버리지")
def outbound(root: Path = Depends(get_root)) -> Any:
    return outbound_coverage.analyze_outbound_and_coverage(root)


@router.get("/alembic", summary="Alembic 마이그레이션 타임라인 & 모델 불일치(drift)")
def alembic(root: Path = Depends(get_root)) -> Any:
    return alembic_tracker.track_alembic(root)


@router.get("/test_map", summary="테스트 지도 (어떤 테스트가 어떤 API를 부르는지)")
def test_map(root: Path = Depends(get_root)) -> Any:
    return testmap_engine.analyze_test_map(root)


@router.get("/env_flow", summary="환경변수 흐름 지도 (Dockerfile·compose·CI·코드)")
def env_flow(root: Path = Depends(get_root)) -> Any:
    return envflow_engine.analyze_env_flow(root)


@router.get("/log_config", summary="로깅 설정·수준별 사용 현황 분석")
def log_config(root: Path = Depends(get_root)) -> Any:
    return loglevel_engine.analyze_logging_config(root)
