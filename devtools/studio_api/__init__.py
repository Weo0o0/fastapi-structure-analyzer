"""FastAPI 구조 분석기의 FastAPI 서버 층 (분석 엔진은 devtools/*.py 그대로 사용).

구조
  app.py           create_app(): FastAPI 앱 조립 (라우터 등록, 상태 보관)
  deps.py          Depends로 주입하는 공용 값 (분석 대상 폴더, 에러 저장소, 스튜디오 포트)
  routers/*.py     기능별 APIRouter — 예전 run_studio.py의 if 라우트를 기능별 파일로 나눔
"""
from .app import create_app

__all__ = ["create_app"]
