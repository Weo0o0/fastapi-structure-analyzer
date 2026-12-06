"""test_audit_race_rules.py — 6일차 TOCTOU(시간·상태) 의심 규칙 테스트 (day6.md §A.7 케이스 1~18).

임시 프로젝트와 실제 샘플에 `audit_engine.run_audit` 을 실행해 TOC-001/TOC-002 탐지와
오탐 방지(FP), 메타데이터, 방어 동작을 검증합니다. 분석 대상 코드는 실행하지 않습니다.
"""
from __future__ import annotations

import ast
import sys
import tempfile
import unittest
from collections import Counter
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
DEVTOOLS = REPO / "devtools"
if str(DEVTOOLS) not in sys.path:
    sys.path.insert(0, str(DEVTOOLS))

import audit_engine  # noqa: E402

VULN = REPO / "samples" / "vuln-demo"
MINI = REPO / "samples" / "mini-library"

ALL_KEYS = {
    "id", "severity", "category", "title", "file", "line", "snippet",
    "risk", "fix", "what", "lesson", "verdict", "func",
}

MODELS = r'''
from sqlalchemy import Boolean, CheckConstraint, Column, Index, Integer, String, UniqueConstraint, text
from sqlalchemy.orm import declarative_base

Base = declarative_base()


class Item(Base):
    __tablename__ = "items"
    id = Column(Integer, primary_key=True)
    stock = Column(Integer, nullable=False, default=0)


class CheckedItem(Base):
    __tablename__ = "checked_items"
    __table_args__ = (CheckConstraint("stock >= 0"),)
    id = Column(Integer, primary_key=True)
    stock = Column(Integer, nullable=False, default=0)


class User(Base):
    __tablename__ = "users"
    id = Column(Integer, primary_key=True)
    email = Column(String, unique=True, nullable=False)


class Loan(Base):
    __tablename__ = "loans"
    id = Column(Integer, primary_key=True)
    item_id = Column(Integer, nullable=False)
    user_id = Column(Integer, nullable=False)
    returned = Column(Boolean, nullable=False, default=False)


class UniqueItemLoan(Base):
    __tablename__ = "unique_item_loans"
    id = Column(Integer, primary_key=True)
    item_id = Column(Integer, unique=True, nullable=False)
    user_id = Column(Integer, nullable=False)


class CompositeLoan(Base):
    __tablename__ = "composite_loans"
    __table_args__ = (UniqueConstraint("item_id", "user_id"),)
    id = Column(Integer, primary_key=True)
    item_id = Column(Integer, nullable=False)
    user_id = Column(Integer, nullable=False)


class SafeLoan(Base):
    __tablename__ = "safe_loans"
    __table_args__ = (
        Index("uq_safe_active_loan", "item_id", unique=True,
              sqlite_where=text("returned = 0"), postgresql_where=text("returned = false")),
    )
    id = Column(Integer, primary_key=True)
    item_id = Column(Integer, nullable=False)
    user_id = Column(Integer, nullable=False)
    returned = Column(Boolean, nullable=False, default=False)


class Author(Base):
    __tablename__ = "authors"
    id = Column(Integer, primary_key=True)
    name = Column(String, unique=True, nullable=False)
'''

ROUTE_HEAD = r'''
import threading
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models import Author, CheckedItem, CompositeLoan, Item, Loan, SafeLoan, UniqueItemLoan, User

router = APIRouter()
MAX_LOANS = 2
'''

SERVICE_INVENTORY = r'''
def change_stock(db, item, change):
    item.stock += change
    db.commit()
'''

CASE01_ROUTE = r'''
from app.services import inventory


@router.post("/items/{item_id}/reserve")
def reserve_item(item_id: int, db: Session = Depends(get_db)):
    item = db.get(Item, item_id)
    if item.stock < 1:
        raise HTTPException(409, "재고 없음")
    inventory.change_stock(db, item, -1)
    return {"stock": item.stock}
'''

CASE02_INLINE = r'''
@router.post("/items/{item_id}/reserve")
def reserve_inline(item_id: int, db: Session = Depends(get_db)):
    item = db.get(Item, item_id)
    if item.stock < 1:
        raise HTTPException(409, "재고 없음")
    item.stock -= 1
    db.commit()
    return {"stock": item.stock}
'''

CASE03_RMW = r'''
@router.post("/items/{item_id}/adjust-aug")
def adjust_aug(item_id: int, delta: int, db: Session = Depends(get_db)):
    item = db.get(Item, item_id)
    item.stock += delta
    db.commit()


@router.post("/items/{item_id}/adjust-binop")
def adjust_binop(item_id: int, delta: int, db: Session = Depends(get_db)):
    item = db.get(Item, item_id)
    item.stock = item.stock + delta
    db.commit()
'''

CASE04_COND_UPDATE = r'''
@router.post("/items/{item_id}/reserve-safe")
def reserve_cond_update(item_id: int, db: Session = Depends(get_db)):
    result = db.execute(update(Item).where(Item.id == item_id, Item.stock >= 1).values(stock=Item.stock - 1))
    db.commit()
    if result.rowcount != 1:
        raise HTTPException(409, "재고 없음")
    return {"ok": True}
'''

CASE05_FOR_UPDATE = r'''
@router.post("/items/{item_id}/reserve-lock")
def reserve_for_update(item_id: int, db: Session = Depends(get_db)):
    item = db.execute(select(Item).where(Item.id == item_id).with_for_update()).scalar_one()
    if item.stock < 1:
        raise HTTPException(409)
    item.stock -= 1
    db.commit()
'''

CASE06_CHECK_ONLY = r'''
@router.get("/items/{item_id}/check")
def check_only(item_id: int, db: Session = Depends(get_db)):
    item = db.get(Item, item_id)
    if item.stock < 1:
        raise HTTPException(409)
    return item
'''

CASE07_NON_DB = r'''
class LocalCounter:
    def __init__(self):
        self.count = 0

    def bump(self):
        self.count += 1


def bump_dict(counters: dict, k: str):
    counters[k] += 1


def unknown_receiver(obj):
    obj.stock -= 1
'''

CASE08_CHECK_CONSTRAINT = r'''
@router.post("/checked/{item_id}/reserve")
def reserve_checked(item_id: int, db: Session = Depends(get_db)):
    item = db.get(CheckedItem, item_id)
    if item.stock < 1:
        raise HTTPException(409)
    try:
        item.stock -= 1
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(409)
'''

CASE09_LOCK = r'''
_lock = threading.Lock()


@router.post("/items/{item_id}/reserve-thread-lock")
def reserve_with_lock(item_id: int, db: Session = Depends(get_db)):
    with _lock:
        item = db.get(Item, item_id)
        if item.stock < 1:
            raise HTTPException(409)
        item.stock -= 1
        db.commit()
'''

CASE10_LOAN_TP = r'''
@router.post("/loans/book")
def loan_book(item_id: int, user_id: int, db: Session = Depends(get_db)):
    existing = db.query(Loan).filter(Loan.item_id == item_id, Loan.returned == False).first()  # noqa: E712
    if existing:
        raise HTTPException(409, "이미 대출 중")
    db.add(Loan(item_id=item_id, user_id=user_id))
    db.commit()
'''

CASE11_UNIQUE_SINGLE = r'''
@router.post("/loans/unique-single")
def loan_unique_single(item_id: int, user_id: int, db: Session = Depends(get_db)):
    existing = db.query(UniqueItemLoan).filter(UniqueItemLoan.item_id == item_id).first()
    if existing:
        raise HTTPException(409)
    db.add(UniqueItemLoan(item_id=item_id, user_id=user_id))
    db.commit()
'''

CASE11_UNIQUE_COMPOSITE = r'''
@router.post("/loans/unique-composite")
def loan_unique_composite(item_id: int, user_id: int, db: Session = Depends(get_db)):
    existing = db.query(CompositeLoan).filter(CompositeLoan.item_id == item_id, CompositeLoan.user_id == user_id).first()
    if existing:
        raise HTTPException(409)
    db.add(CompositeLoan(item_id=item_id, user_id=user_id))
    db.commit()
'''

CASE11_UNIQUE_PARTIAL = r'''
@router.post("/loans/unique-partial")
def loan_unique_partial(item_id: int, user_id: int, db: Session = Depends(get_db)):
    existing = db.query(SafeLoan).filter(SafeLoan.item_id == item_id, SafeLoan.returned == False).first()  # noqa: E712
    if existing:
        raise HTTPException(409)
    db.add(SafeLoan(item_id=item_id, user_id=user_id))
    db.commit()
'''

CASE12_GET_OR_CREATE = r'''
def create_author(author_name: str, db: Session):
    author = db.query(Author).filter(Author.name == author_name).first()
    if not author:
        author = Author(name=author_name)
        db.add(author)
    db.commit()
    return author
'''

CASE13_COUNT_TP = r'''
@router.post("/loans/limit")
def loan_limit(user_id: int, item_id: int, db: Session = Depends(get_db)):
    n = db.query(Loan).filter(Loan.user_id == user_id, Loan.returned == False).count()  # noqa: E712
    if n >= MAX_LOANS:
        raise HTTPException(409, "대출 한도 초과")
    db.add(Loan(item_id=item_id, user_id=user_id))
    db.commit()
'''

CASE13_COUNT_FP = r'''
@router.post("/loans/limit-safe")
def loan_limit_safe(user_id: int, item_id: int, db: Session = Depends(get_db)):
    db.execute(select(User).where(User.id == user_id).with_for_update()).scalar_one_or_none()
    n = db.query(Loan).filter(Loan.user_id == user_id, Loan.returned == False).count()  # noqa: E712
    if n >= MAX_LOANS:
        raise HTTPException(409, "대출 한도 초과")
    db.add(Loan(item_id=item_id, user_id=user_id))
    db.commit()
'''

CASE16_UNRESOLVED_CALL = r'''
from missing_pkg import external_inventory


@router.post("/items/{item_id}/reserve-ext")
def reserve_external(item_id: int, db: Session = Depends(get_db)):
    item = db.get(Item, item_id)
    if item.stock < 1:
        raise HTTPException(409)
    external_inventory.change_stock(db, item, -1)
'''


def _line_of(src: str, needle: str) -> int:
    for idx, line in enumerate(src.splitlines(), start=1):
        if needle in line:
            return idx
    raise AssertionError(f"needle not found: {needle}")


class RaceRuleTests(unittest.TestCase):
    def audit(self, files: dict[str, str]) -> dict:
        td = tempfile.TemporaryDirectory()
        self.addCleanup(td.cleanup)
        root = Path(td.name)
        full = {"app/__init__.py": "", "app/models.py": MODELS, **files}
        for rel, content in full.items():
            p = root / rel
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(content, encoding="utf-8")
        return audit_engine.run_audit(root)

    def one(self, code: str) -> tuple[dict, str]:
        src = ROUTE_HEAD + code
        return self.audit({"app/routes.py": src}), src

    @staticmethod
    def toc(res: dict) -> list[dict]:
        return [f for f in res["findings"] if f["id"].startswith("TOC-")]

    def test_fixture_snippets_are_valid_python(self):
        # 문법 오류가 있으면 run_audit 이 건너뛰어 0건 테스트가 우연히 통과할 수 있으므로 먼저 확인
        ast.parse(MODELS)
        ast.parse(SERVICE_INVENTORY)
        for code in (
            CASE01_ROUTE, CASE02_INLINE, CASE03_RMW, CASE04_COND_UPDATE, CASE05_FOR_UPDATE,
            CASE06_CHECK_ONLY, CASE07_NON_DB, CASE08_CHECK_CONSTRAINT, CASE09_LOCK, CASE10_LOAN_TP,
            CASE11_UNIQUE_SINGLE, CASE11_UNIQUE_COMPOSITE, CASE11_UNIQUE_PARTIAL,
            CASE12_GET_OR_CREATE, CASE13_COUNT_TP, CASE13_COUNT_FP, CASE16_UNRESOLVED_CALL,
        ):
            ast.parse(ROUTE_HEAD + code)

    def test_case01_toc001_router_check_and_service_write(self):
        route_src = ROUTE_HEAD + CASE01_ROUTE
        res = self.audit({
            "app/services/__init__.py": "",
            "app/services/inventory.py": SERVICE_INVENTORY,
            "app/routes.py": route_src,
        })
        fs = self.toc(res)
        self.assertEqual(len(fs), 1, fs)
        f = fs[0]
        self.assertEqual((f["id"], f["severity"], f["file"], f["func"]),
                         ("TOC-001", "HIGH", "app/routes.py", "reserve_item"))
        self.assertEqual(f["line"], _line_of(route_src, "if item.stock < 1:"))
        self.assertEqual([x for x in fs if x["file"] == "app/services/inventory.py"], [])

    def test_case02_toc001_same_function_check_and_write(self):
        res, src = self.one(CASE02_INLINE)
        fs = self.toc(res)
        self.assertEqual([(f["id"], f["severity"], f["func"], f["line"]) for f in fs],
                         [("TOC-001", "HIGH", "reserve_inline", _line_of(src, "if item.stock < 1:"))])

    def test_case03_toc001_read_modify_write_only(self):
        res, src = self.one(CASE03_RMW)
        fs = self.toc(res)
        self.assertEqual(
            sorted((f["id"], f["severity"], f["func"], f["line"]) for f in fs),
            sorted([
                ("TOC-001", "MEDIUM", "adjust_aug", _line_of(src, "item.stock += delta")),
                ("TOC-001", "MEDIUM", "adjust_binop", _line_of(src, "item.stock = item.stock + delta")),
            ]),
        )

    def test_case04_toc001_fp_conditional_update(self):
        res, _ = self.one(CASE04_COND_UPDATE)
        self.assertEqual(self.toc(res), [])

    def test_case05_toc001_fp_with_for_update(self):
        res, _ = self.one(CASE05_FOR_UPDATE)
        self.assertEqual(self.toc(res), [])

    def test_case06_toc001_fp_check_without_write(self):
        res, _ = self.one(CASE06_CHECK_ONLY)
        self.assertEqual(self.toc(res), [])

    def test_case07_toc001_fp_non_db_counters_and_unknown_receiver(self):
        res, _ = self.one(CASE07_NON_DB)
        self.assertEqual(self.toc(res), [])

    def test_case08_toc001_fp_check_constraint_with_integrity_error(self):
        res, _ = self.one(CASE08_CHECK_CONSTRAINT)
        self.assertEqual(self.toc(res), [])

    def test_case09_toc001_in_process_lock_reports_low(self):
        res, _ = self.one(CASE09_LOCK)
        fs = self.toc(res)
        self.assertEqual(len(fs), 1, fs)
        self.assertEqual((fs[0]["id"], fs[0]["severity"], fs[0]["func"]),
                         ("TOC-001", "LOW", "reserve_with_lock"))
        self.assertIn("프로세스 내 락", fs[0]["title"])

    def test_case10_toc002_duplicate_check_then_add_tp(self):
        res, src = self.one(CASE10_LOAN_TP)
        fs = self.toc(res)
        self.assertEqual([(f["id"], f["severity"], f["func"], f["line"]) for f in fs],
                         [("TOC-002", "HIGH", "loan_book", _line_of(src, "existing = db.query(Loan)"))])

    def test_case11_toc002_fp_unique_constraints(self):
        for name, code in (
            ("single", CASE11_UNIQUE_SINGLE),
            ("composite", CASE11_UNIQUE_COMPOSITE),
            ("partial", CASE11_UNIQUE_PARTIAL),
        ):
            with self.subTest(kind=name):
                res, _ = self.one(code)
                self.assertEqual(self.toc(res), [])

    def test_case12_toc002_fp_get_or_create_unique_column(self):
        res, _ = self.one(CASE12_GET_OR_CREATE)
        self.assertEqual(self.toc(res), [])

    def test_case13_toc002_count_limit_tp_and_for_update_fp(self):
        res_tp, src_tp = self.one(CASE13_COUNT_TP)
        fs = self.toc(res_tp)
        self.assertEqual([(f["id"], f["severity"], f["func"], f["line"]) for f in fs],
                         [("TOC-002", "MEDIUM", "loan_limit", _line_of(src_tp, "n = db.query(Loan)"))])
        self.assertIn("개수 제한", fs[0]["title"])

        res_fp, _ = self.one(CASE13_COUNT_FP)
        self.assertEqual(self.toc(res_fp), [])

    def test_case14_real_vuln_demo(self):
        res = audit_engine.run_audit(VULN)
        fs = self.toc(res)
        got = Counter((f["id"], f["severity"], f["file"], f["func"]) for f in fs)
        expected = Counter([
            ("TOC-001", "HIGH", "app/routers/race.py", "reserve_item_vulnerable"),
            ("TOC-001", "MEDIUM", "app/routers/race.py", "adjust_stock_vulnerable"),
            ("TOC-002", "HIGH", "app/routers/race.py", "loan_book_vulnerable"),
            ("TOC-002", "MEDIUM", "app/routers/race.py", "loan_limit_vulnerable"),
        ])
        self.assertEqual(got, expected)
        race_src = (VULN / "app" / "routers" / "race.py").read_text(encoding="utf-8")
        reserve_finding = next(f for f in fs if f["func"] == "reserve_item_vulnerable")
        self.assertEqual(reserve_finding["line"], _line_of(race_src, "if item.stock < 1:"))
        safe_funcs = {"reserve_item_safe", "reserve_item_lock_safe", "loan_book_safe", "loan_limit_safe", "change_stock"}
        self.assertEqual([f for f in fs if f["func"] in safe_funcs], [])

    def test_case15_real_mini_library(self):
        res = audit_engine.run_audit(MINI)
        self.assertEqual(self.toc(res), [])
        self.assertEqual(len(res["findings"]), 10)

    def test_case16_unresolved_callee_import_returns_zero_without_error(self):
        res, _ = self.one(CASE16_UNRESOLVED_CALL)
        self.assertEqual(self.toc(res), [])

    def test_case17_finding_keys_and_p36_metadata(self):
        res, _ = self.one(CASE02_INLINE + CASE10_LOAN_TP)
        fs = self.toc(res)
        self.assertEqual({f["id"] for f in fs}, {"TOC-001", "TOC-002"})
        for rule_id in ("TOC-001", "TOC-002"):
            self.assertEqual(audit_engine.RULE_META[rule_id]["lesson"], "P36")
            self.assertEqual(audit_engine.RULE_META[rule_id]["verdict"], "suspected")
        for f in fs:
            self.assertTrue(ALL_KEYS <= set(f), f["id"])
            self.assertEqual(f["lesson"], "P36", f["id"])
            self.assertEqual(f["verdict"], "suspected", f["id"])
            self.assertTrue(f["what"].strip(), f["id"])
            for token in ("UPDATE", "유니크", "with_for_update"):
                self.assertIn(token, f["fix"], (f["id"], token))

    def test_case18_mixed_syntax_error_file_does_not_crash(self):
        route_src = ROUTE_HEAD + CASE02_INLINE
        res = self.audit({
            "app/routes.py": route_src,
            "app/broken.py": "def oops(:\n    pass\n",
        })
        fs = self.toc(res)
        self.assertEqual([(f["id"], f["severity"], f["file"], f["func"]) for f in fs],
                         [("TOC-001", "HIGH", "app/routes.py", "reserve_inline")])
        self.assertEqual([f for f in res["findings"] if f["file"] == "app/broken.py"], [])

    def test_uninitialized_annotation_keeps_same_and_other_file_findings(self):
        annotated = CASE10_LOAN_TP.replace(
            "    existing = db.query(Loan)", "    marker: int\n    existing = db.query(Loan)", 1
        )
        res = self.audit({
            "app/routes.py": ROUTE_HEAD + annotated,
            "app/other.py": ROUTE_HEAD + CASE10_LOAN_TP.replace("loan_book", "other_loan_book"),
        })
        self.assertEqual(
            {(f["file"], f["func"]) for f in self.toc(res)},
            {("app/routes.py", "loan_book"), ("app/other.py", "other_loan_book")},
        )


if __name__ == "__main__":
    unittest.main()
