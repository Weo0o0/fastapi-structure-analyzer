"""도우미 모듈.

이 문서 문자열에는 FastAPI( 와 Depends( 와 db.commit( 와 HTTPException( 가 글자로만 나옵니다.
yield 와 select( 도 마찬가지입니다.
"""
import selectors  # expect: 📥
from pydantic_settings import BaseSettings  # expect: 📥
from starlette.middleware.base import BaseHTTPMiddleware  # expect: 📥
from sqlalchemy import Column, Integer, select  # expect: 📥
from sqlalchemy.orm import DeclarativeBase  # expect: 📥

HELP = "call db.commit() after session.add(obj)"  # expect: none
SQL_DOC = """
SELECT title FROM books -- select( inside a string
"""


class Settings(BaseSettings):  # expect: ⚙️
    name: str = "demo"


class Timing(BaseHTTPMiddleware):  # expect: 📦
    async def dispatch(self, request, call_next):  # expect: ⚙️
        print("HTTPException( would be wrong here")  # expect: none
        return await call_next(request)  # expect: 📤


def pick(sel):  # expect: ⚙️
    return selectors.select(sel)  # expect: 📤


def numbers():  # expect: ⚙️
    yield 1  # expect: 🔁


def log(msg, repo):  # expect: ⚙️
    print(f"yield: {msg}")  # expect: none
    repo.commit("release")  # expect: none
    note = "Depends(get_db)"  # expect: none
    x = 1  # FastAPI( placeholder in a comment
    return note, x  # expect: 📤


class Base(DeclarativeBase):  # expect: 🧬
    pass


class Book(Base):  # expect: 🗄️
    __tablename__ = "books"  # expect: 🏷️
    id = Column(Integer, primary_key=True)  # expect: 🧱


def list_books(db):  # expect: ⚙️
    rows = db.execute(select(Book)).all()  # expect: 🔍
    db.commit()  # expect: 💾
    return rows  # expect: 📤
