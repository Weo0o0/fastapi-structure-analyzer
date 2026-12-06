# 학습용 취약 예제 — 실제 배포 금지
# 이 파일의 *_vulnerable 함수는 일부러 취약하게 만든 것입니다. 분석기(진단)가 잡아내는지 보기 위한 예제이며 서버로 띄워 외부에 공개하지 마세요.
"""OS 명령어 삽입(P31): 셸 문자열 대신 검증 + 리스트 인자."""
import ipaddress
import os
import subprocess

from fastapi import APIRouter, HTTPException

router = APIRouter(prefix="/system", tags=["system"])


@router.get("/ping-vulnerable")
def ping_vulnerable(host: str):
    exit_code = os.system(f"ping -c 1 {host}")
    return {"exit_code": exit_code}


@router.get("/echo-vulnerable")
def echo_vulnerable(text: str):
    done = subprocess.run(f"echo {text}", shell=True, capture_output=True, text=True)
    return {"output": done.stdout}


@router.get("/ping-safe")
def ping_safe(host: str):
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        raise HTTPException(status_code=400, detail="올바른 IP 주소가 아닙니다.")
    done = subprocess.run(["ping", "-c", "1", str(ip)], check=False, capture_output=True, timeout=5)
    return {"exit_code": done.returncode}
