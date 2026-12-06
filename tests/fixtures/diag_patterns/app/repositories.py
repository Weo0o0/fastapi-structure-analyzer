from sqlalchemy import text, update
from sqlalchemy.orm import Session

from app.models import Book

ORDER_COLUMNS = {"title": "title", "stock": "stock"}


def add_to_stock_orm(db: Session, book_id: int, change: int) -> bool:
    stmt = (
        update(Book)
        .where(Book.id == book_id, Book.stock + change >= 0)
        .values(stock=Book.stock + change)
        .execution_options(synchronize_session=False)
    )
    return db.execute(stmt).rowcount == 1


def stock_report_safe(db: Session, keyword: str, order_by: str) -> list[dict]:
    sql = text(f"""
        SELECT id, title, stock
        FROM books
        WHERE title LIKE :pattern
        ORDER BY {ORDER_COLUMNS[order_by]}, id
    """)
    rows = db.execute(sql, {"pattern": f"%{keyword}%"}).mappings()
    return [dict(r) for r in rows]


def delete_book_repo(db: Session, book: Book) -> None:
    db.delete(book)


def add_log_repo(db: Session, title: str) -> None:
    db.add(Book(title=title, stock=1))


def orphan_add_repo(db: Session, title: str) -> None:
    db.add(Book(title=title, stock=1))
