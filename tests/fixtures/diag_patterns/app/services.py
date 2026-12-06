from sqlalchemy.orm import Session

from app import repositories as repo
from app.models import Book


def change_stock_helper(db: Session, title: str) -> None:
    repo.add_log_repo(db, title)


def create_book_service(db: Session, title: str) -> None:
    change_stock_helper(db, title)
    db.commit()


def delete_book_service(db: Session, book: Book) -> None:
    repo.delete_book_repo(db, book)
    db.commit()


def broken_service_no_commit(db: Session, title: str) -> None:
    repo.orphan_add_repo(db, title)
