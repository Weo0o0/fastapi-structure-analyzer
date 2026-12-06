# 학습용 취약 예제 — 실제 배포 금지
# 이 파일의 *_vulnerable 함수는 일부러 취약하게 만든 것입니다. 분석기(진단)가 잡아내는지 보기 위한 예제이며 서버로 띄워 외부에 공개하지 마세요.
"""SQL 삽입(P30): 문자열로 SQL 을 만드는 것과 바인딩·허용 목록의 차이."""
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import Item

router = APIRouter(prefix="/sqli", tags=["sqli"])

ORDER_COLUMNS = {"title": "title", "price": "price"}


class ItemOut(BaseModel):
    id: int
    title: str
    price: int


@router.get("/search-direct-vulnerable")
def search_direct_vulnerable(q: str = "", db: Session = Depends(get_db)):
    rows = db.execute(text(f"SELECT id, title FROM items WHERE title LIKE '%{q}%'")).all()
    return [{"id": r.id, "title": r.title} for r in rows]


@router.get("/search-indirect-vulnerable")
def search_indirect_vulnerable(q: str = "", db: Session = Depends(get_db)):
    sql = f"SELECT id, title FROM items WHERE title = '{q}'"
    rows = db.execute(text(sql)).all()
    return [{"id": r.id, "title": r.title} for r in rows]


@router.get("/sort-vulnerable")
def sort_vulnerable(sort: str = "title", db: Session = Depends(get_db)):
    items = db.query(Item).order_by(text(sort)).all()
    return [{"id": i.id, "title": i.title, "price": i.price} for i in items]


@router.get("/search-bound-safe", response_model=list[ItemOut])
def search_bound_safe(q: str = "", limit: int = 20, db: Session = Depends(get_db)):
    rows = db.execute(
        text("SELECT id, title, price FROM items WHERE title LIKE :q LIMIT :n"),
        {"q": f"%{q}%", "n": limit},
    ).all()
    return [ItemOut(id=r.id, title=r.title, price=r.price) for r in rows]


@router.get("/sort-allowlist-safe", response_model=list[ItemOut])
def sort_allowlist_safe(order_by: str = "title", limit: int = 20, db: Session = Depends(get_db)):
    if order_by not in ORDER_COLUMNS:
        raise HTTPException(status_code=400, detail="order_by 는 title 또는 price 만 가능합니다.")
    rows = db.execute(
        text(f"SELECT id, title, price FROM items ORDER BY {ORDER_COLUMNS[order_by]} LIMIT :n"),
        {"n": limit},
    ).all()
    return [ItemOut(id=r.id, title=r.title, price=r.price) for r in rows]
