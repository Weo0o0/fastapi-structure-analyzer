"""책 등록/조회 핵심 로직."""
from sqlalchemy.orm import Session

from app.models.book import Book, Author


def list_books(db: Session):
    books = db.query(Book).all()
    # N+1: 루프에서 author를 하나씩 추가 조회
    result = []
    for book in books:
        result.append({"id": book.id, "title": book.title, "author": book.author.name})
    return result


def create_book(db: Session, title: str, isbn: str, author_name: str) -> Book:
    author = db.query(Author).filter(Author.name == author_name).first()
    if not author:
        author = Author(name=author_name)
        db.add(author)
        db.commit()
        db.refresh(author)
    book = Book(title=title, isbn=isbn, author_id=author.id)
    db.add(book)
    db.commit()
    db.refresh(book)
    return book
