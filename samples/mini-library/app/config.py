"""환경 설정 (학습용 샘플).

⚠️ 아래 값은 모두 가짜(FAKE)입니다. 진단기(🛡️ 진단)가 "약한 기본값"과 "하드코딩 비밀번호"를
   어떻게 잡아내는지 보여주려고 일부러 나쁜 예시로 적어 두었습니다. 실제 프로젝트에서는 이렇게 쓰지 마세요.
"""
import os

JWT_SECRET = os.getenv("JWT_SECRET", "FAKE-weak-default-for-demo")
DATABASE_URL = os.getenv("DATABASE_URL", "sqlite:///./library.db")
PASSWORD = "FAKE-demo-password-0000"
LOG_LEVEL = os.getenv("LOG_LEVEL", "INFO")
