# 학습용 취약 예제 — 실제 배포 금지
# 이 파일의 *_vulnerable 함수는 일부러 취약하게 만든 것입니다. 분석기(진단)가 잡아내는지 보기 위한 예제이며 서버로 띄워 외부에 공개하지 마세요.
from sqlalchemy import Boolean, Column, Index, Integer, String, text

from app.database import Base


class Item(Base):
    __tablename__ = "items"
    id = Column(Integer, primary_key=True)
    title = Column(String, nullable=False)
    price = Column(Integer, nullable=False)
    stock = Column(Integer, nullable=False, default=0)


class User(Base):
    __tablename__ = "users"
    id = Column(Integer, primary_key=True)
    email = Column(String, unique=True, nullable=False)
    password = Column(String, nullable=False)  # 일부러 이 이름: SEC-015 LOW(컬럼 이름) 시연
    role = Column(String, nullable=False, default="user")


class Document(Base):
    __tablename__ = "documents"
    id = Column(Integer, primary_key=True)
    owner_id = Column(Integer, nullable=False)
    title = Column(String, nullable=False)


class Loan(Base):  # 일부러 유니크 없음: 같은 책이 두 번 대출될 수 있음 (TOC-002)
    __tablename__ = "loans"
    id = Column(Integer, primary_key=True)
    item_id = Column(Integer, nullable=False)
    user_id = Column(Integer, nullable=False)
    returned = Column(Boolean, nullable=False, default=False)


class SafeLoan(Base):  # 대출 중(returned=0)인 책은 한 권당 한 행만: DB 가 중복을 막음
    __tablename__ = "safe_loans"
    __table_args__ = (
        Index("uq_safe_active_loan", "item_id", unique=True,
              sqlite_where=text("returned = 0"), postgresql_where=text("returned = false")),
    )
    id = Column(Integer, primary_key=True)
    item_id = Column(Integer, nullable=False)
    user_id = Column(Integer, nullable=False)
    returned = Column(Boolean, nullable=False, default=False)
