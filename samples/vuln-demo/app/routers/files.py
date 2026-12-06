# 학습용 취약 예제 — 실제 배포 금지
# 이 파일의 *_vulnerable 함수는 일부러 취약하게 만든 것입니다. 분석기(진단)가 잡아내는지 보기 위한 예제이며 서버로 띄워 외부에 공개하지 마세요.
"""경로 조작(P30)과 파일 업로드(P31). 경로·업로드 이름은 쿼리 파라미터(?name=)로 받습니다."""
import os
import uuid
from pathlib import Path

from fastapi import APIRouter, File, HTTPException, UploadFile
from fastapi.responses import FileResponse

router = APIRouter(prefix="/files", tags=["files"])

FILES_DIR = Path(__file__).resolve().parents[2] / "data" / "files"
FILES_DIR_STR = str(FILES_DIR)
UPLOAD_DIR = Path(os.environ.get("UPLOAD_DIR", "uploads"))  # 테스트는 tmp_path 로 바꿉니다

SUFFIX_ALLOW = {".png"}
MAX_UPLOAD_BYTES = 100 * 1024
PNG_MAGIC = b"\x89PNG\r\n\x1a\n"


@router.get("/download-vulnerable")
def download_vulnerable(name: str):
    return FileResponse(FILES_DIR / name)


@router.get("/download-startswith-vulnerable")
def download_startswith_vulnerable(name: str):
    path = os.path.join(FILES_DIR_STR, name)
    if not path.startswith(FILES_DIR_STR):  # 일부러 나쁜 예: data/files_evil/ 같은 형제 폴더를 통과시킵니다
        raise HTTPException(status_code=404, detail="파일을 찾을 수 없습니다.")
    return FileResponse(path)


@router.get("/download-safe")
def download_safe(name: str):
    path = (FILES_DIR / name).resolve()
    if not path.is_relative_to(FILES_DIR.resolve()):
        raise HTTPException(status_code=404, detail="파일을 찾을 수 없습니다.")
    if not path.is_file():
        raise HTTPException(status_code=404, detail="파일을 찾을 수 없습니다.")
    return FileResponse(path)


@router.post("/upload-vulnerable", status_code=201)
async def upload_vulnerable(file: UploadFile = File(...)):
    data = await file.read()
    saved = uuid.uuid4().hex
    UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
    with open(UPLOAD_DIR / saved, "wb") as f:
        f.write(data)
    return {"saved": saved}


@router.post("/upload-ext-only-vulnerable", status_code=201)
async def upload_ext_only_vulnerable(file: UploadFile = File(...)):
    if Path(file.filename or "").suffix.lower() not in SUFFIX_ALLOW:
        raise HTTPException(status_code=400, detail="png 파일만 올릴 수 있습니다.")
    data = await file.read()
    saved = uuid.uuid4().hex
    UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
    with open(UPLOAD_DIR / saved, "wb") as f:
        f.write(data)
    return {"saved": saved}


@router.post("/upload-safe", status_code=201)
async def upload_safe(file: UploadFile = File(...)):
    if Path(file.filename or "").suffix.lower() not in SUFFIX_ALLOW:
        raise HTTPException(status_code=400, detail="png 파일만 올릴 수 있습니다.")
    data = await file.read(MAX_UPLOAD_BYTES + 1)
    if len(data) > MAX_UPLOAD_BYTES:
        raise HTTPException(status_code=413, detail="파일이 너무 큽니다.")
    if not data.startswith(PNG_MAGIC):
        raise HTTPException(status_code=400, detail="png 내용이 아닙니다.")
    saved = f"{uuid.uuid4().hex}.png"
    UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
    with open(UPLOAD_DIR / saved, "wb") as f:
        f.write(data)
    return {"saved": saved}
