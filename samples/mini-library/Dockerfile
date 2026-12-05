# 학습용 샘플 (P26) — 실제 비밀값은 넣지 않습니다.
ARG PYTHON_VERSION=3.12
FROM python:${PYTHON_VERSION}-slim
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    LOG_LEVEL=INFO
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY . .
RUN useradd --create-home appuser
USER appuser
EXPOSE 8000
# 컨테이너 안에서는 0.0.0.0이어야 밖에서 접속됩니다. 내 컴퓨터에 열리는 범위는 compose의 ports(127.0.0.1)로 제한합니다.
CMD ["uvicorn", "main:app", "--host", "0.0.0.0", "--port", "8000", "--log-level", "info"]
