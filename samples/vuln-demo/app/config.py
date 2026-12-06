# 학습용 취약 예제 — 실제 배포 금지
# 이 파일의 *_vulnerable 함수는 일부러 취약하게 만든 것입니다. 분석기(진단)가 잡아내는지 보기 위한 예제이며 서버로 띄워 외부에 공개하지 마세요.
import os

# 아래 두 줄은 일부러 나쁜 예입니다 (모두 FAKE 값).
SECRET_KEY = "FAKE-hardcoded-secret-0000"
JWT_SECRET = os.getenv("JWT_SECRET", "FAKE-weak-default")

# 안전한 예: 비밀 이름이 아니라서 진단이 없습니다.
APP_NAME = os.environ.get("APP_NAME", "vuln-demo")
