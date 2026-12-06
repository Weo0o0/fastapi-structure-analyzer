# 학습용 취약 예제 — 실제 배포 금지
# 이 파일의 *_vulnerable 함수는 일부러 취약하게 만든 것입니다. 분석기(진단)가 잡아내는지 보기 위한 예제이며 서버로 띄워 외부에 공개하지 마세요.
"""시간·상태 경쟁(P36): 확인한 뒤 쓰는 사이의 틈(TOCTOU)과 안전한 해결 3종(조건부 UPDATE·유니크·행 잠금).

참고: SQLite 는 FOR UPDATE 를 무시합니다. 동시성 시험은 PostgreSQL 에서 해야 정확합니다.
"""
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import Item, Loan, SafeLoan, User
from app.services import inventory

router = APIRouter(prefix="/race", tags=["race"])

MAX_LOANS = 2


@router.post("/items/{item_id}/reserve-vulnerable")
def reserve_item_vulnerable(item_id: int, db: Session = Depends(get_db)):
    item = db.get(Item, item_id)
    if item.stock < 1:
        raise HTTPException(status_code=409, detail="재고 없음")
    inventory.change_stock(db, item, -1)
    return {"stock": item.stock}


@router.post("/items/{item_id}/adjust-vulnerable")
def adjust_stock_vulnerable(item_id: int, delta: int, db: Session = Depends(get_db)):
    item = db.get(Item, item_id)
    item.stock += delta
    db.commit()
    return {"stock": item.stock}


@router.post("/loans/book-vulnerable")
def loan_book_vulnerable(item_id: int, user_id: int, db: Session = Depends(get_db)):
    existing = db.query(Loan).filter(Loan.item_id == item_id, Loan.returned == False).first()  # noqa: E712
    if existing:
        raise HTTPException(status_code=409, detail="이미 대출 중")
    db.add(Loan(item_id=item_id, user_id=user_id))
    db.commit()
    return {"item_id": item_id, "user_id": user_id}


@router.post("/loans/limit-vulnerable")
def loan_limit_vulnerable(user_id: int, item_id: int, db: Session = Depends(get_db)):
    n = db.query(Loan).filter(Loan.user_id == user_id, Loan.returned == False).count()  # noqa: E712
    if n >= MAX_LOANS:
        raise HTTPException(status_code=409, detail="대출 한도 초과")
    db.add(Loan(item_id=item_id, user_id=user_id))
    db.commit()
    return {"item_id": item_id, "user_id": user_id}


@router.post("/items/{item_id}/reserve-safe")
def reserve_item_safe(item_id: int, db: Session = Depends(get_db)):
    result = db.execute(update(Item).where(Item.id == item_id, Item.stock >= 1).values(stock=Item.stock - 1))
    db.commit()
    if result.rowcount != 1:
        raise HTTPException(status_code=409, detail="재고 없음")
    return {"stock": db.get(Item, item_id).stock}


@router.post("/items/{item_id}/reserve-lock-safe")
def reserve_item_lock_safe(item_id: int, db: Session = Depends(get_db)):
    item = db.execute(select(Item).where(Item.id == item_id).with_for_update()).scalar_one_or_none()
    if item is None:
        raise HTTPException(status_code=404, detail="없는 상품")
    if item.stock < 1:
        raise HTTPException(status_code=409, detail="재고 없음")
    item.stock -= 1
    db.commit()
    return {"stock": item.stock}


@router.post("/loans/book-safe")
def loan_book_safe(item_id: int, user_id: int, db: Session = Depends(get_db)):
    try:
        db.add(SafeLoan(item_id=item_id, user_id=user_id))
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(status_code=409, detail="이미 대출 중")
    return {"item_id": item_id, "user_id": user_id}


@router.post("/loans/limit-safe")
def loan_limit_safe(user_id: int, item_id: int, db: Session = Depends(get_db)):
    owner = db.execute(select(User).where(User.id == user_id).with_for_update()).scalar_one_or_none()
    if owner is None:
        raise HTTPException(status_code=404, detail="없는 사용자")
    n = db.query(Loan).filter(Loan.user_id == user_id, Loan.returned == False).count()  # noqa: E712
    if n >= MAX_LOANS:
        raise HTTPException(status_code=409, detail="대출 한도 초과")
    db.add(Loan(item_id=item_id, user_id=user_id))
    db.commit()
    return {"item_id": item_id, "user_id": user_id}
