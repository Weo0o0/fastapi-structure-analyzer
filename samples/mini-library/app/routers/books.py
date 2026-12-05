from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app.database import get_db
from app.schemas.book import BookCreate, BookOut
from app.services import book_service

router = APIRouter(prefix="/books", tags=["books"])


@router.get("", response_model=list[BookOut])
def list_books(db: Session = Depends(get_db)):
    rows = book_service.list_books(db)
    return [
        BookOut(id=r["id"], title=r["title"], isbn="", author_name=r["author"])
        for r in rows
    ]


@router.post("", response_model=BookOut, status_code=201)
def create_book(payload: BookCreate, db: Session = Depends(get_db)):
    book = book_service.create_book(db, payload.title, payload.isbn, payload.author_name)
    return BookOut(id=book.id, title=book.title, isbn=book.isbn or "", author_name=payload.author_name)


@router.delete("/{book_id}")
def delete_book(book_id: int, db: Session = Depends(get_db)):
    # 인증 없는 삭제 — 인가 매트릭스에서 PUBLIC WRITE로 잡혀야 함
    book = db.query(__import__("app.models.book", fromlist=["Book"]).Book).filter_by(id=book_id).first()
    if not book:
        raise HTTPException(status_code=404, detail="책을 찾을 수 없습니다.")
    # 동적 SQL 예시 (진단용)
    db.execute(__import__("sqlalchemy").text(f"DELETE FROM books WHERE id = {book_id}"))
    db.commit()
    return {"ok": True}


# ⚠️ 학습용 취약 예시: eval()은 외부 입력으로 임의 코드를 실행할 수 있어 진단기가 HIGH로 표시합니다.
#    이 샘플은 실제로 서버를 띄우는 용도가 아니라 "분석 대상"으로만 씁니다.
@router.get("/debug")
def debug_eval(expr: str = "1+1"):
    return {"result": eval(expr)}
