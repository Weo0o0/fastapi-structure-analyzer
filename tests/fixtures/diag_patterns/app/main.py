import re
import uuid
from pathlib import Path

from fastapi import Depends, FastAPI, HTTPException, status
from fastapi.responses import FileResponse
from sqlalchemy import text

from app.models import Book

app = FastAPI()

FILES_DIR = Path("files").resolve()
COVER_DIR = Path("uploads/covers")
COVER_NAME = re.compile(r"[0-9a-f]{32}\.(png|jpg)")


def safe_path(name: str) -> Path:
    path = (FILES_DIR / name).resolve()
    if not path.is_relative_to(FILES_DIR):
        raise HTTPException(status_code=400, detail="invalid")
    return path


def save_cover_safe(data: bytes, ext: str) -> str:
    filename = f"{uuid.uuid4().hex}{ext}"
    (COVER_DIR / filename).write_bytes(data)
    return f"/covers/{filename}"


@app.get("/health")
def health_check(db=Depends(lambda: None)):
    db.execute(text("SELECT 1"))
    db.query(Book).first()
    return {"status": "ok"}


@app.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
def logout_204(db=Depends(lambda: None)):
    db.query(Book).first()
    db.commit()


@app.delete("/books/{book_id}", status_code=204)
def delete_book_204(book_id: int, db=Depends(lambda: None)):
    book = db.query(Book).filter_by(id=book_id).first()
    if book:
        db.delete(book)
        db.commit()


@app.get("/files/safe")
def download_safe_helper(name: str):
    path = safe_path(name)
    return FileResponse(path)


@app.get("/covers/{filename}")
def get_cover_fullmatch(filename: str):
    if not COVER_NAME.fullmatch(filename):
        raise HTTPException(status_code=404)
    path = COVER_DIR / filename
    return FileResponse(path)


@app.get("/files/unsafe")
def download_unsafe(name: str):
    return FileResponse(FILES_DIR / name)


@app.get("/sql/unsafe")
def sql_unsafe(q: str, db=Depends(lambda: None)):
    sql = "SELECT * FROM books WHERE title = '" + q + "'"
    return db.execute(text(sql)).all()
