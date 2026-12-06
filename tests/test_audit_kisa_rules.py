"""test_audit_kisa_rules.py — 5일차 KISA형 보안 규칙 (day5.md §6.1 케이스 1~23).

임시 프로젝트에 파이썬 파일을 써 놓고 `audit_engine.run_audit(tmp)` 를 호출한 뒤,
`findings` 의 (id, severity, func) 를 명세의 기대값과 정확히 비교합니다. 대상 코드는 실행하지 않습니다(문자열로만 존재).
"""
from __future__ import annotations

import ast
import sys
import tempfile
import unittest
from unittest import mock
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
DEVTOOLS = REPO / "devtools"
if str(DEVTOOLS) not in sys.path:
    sys.path.insert(0, str(DEVTOOLS))

import audit_engine  # noqa: E402
import audit_rules_kisa  # noqa: E402

HEAD = r'''
import hashlib, hmac, html, ipaddress, os, shlex, subprocess, uuid
from pathlib import Path
from typing import Literal
from fastapi import APIRouter, Depends, File, Header, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse
from pydantic import BaseModel
from sqlalchemy import text

router = APIRouter()


class Credentials(BaseModel):
    email: str
    password: str

'''

AUTH = r'''
def get_current_user(authorization: str = Header(default="")):
    if not authorization:
        raise HTTPException(status_code=401)
    return {"id": 1}


def require_admin(user=Depends(get_current_user)):
    if user.role != "admin":
        raise HTTPException(status_code=403)
    return user

'''

SQL_TP = r'''
@router.get("/a")
def direct(q: str, db=Depends(get_db)):
    return db.execute(text(f"SELECT * FROM items WHERE title LIKE '%{q}%'")).all()


@router.get("/b")
def indirect(q: str, db=Depends(get_db)):
    sql = f"SELECT * FROM items WHERE title = '{q}'"
    return db.execute(text(sql)).all()


@router.get("/c")
def sort_by(sort: str, db=Depends(get_db)):
    return db.query(Item).order_by(text(sort)).all()
'''

SQL_FP = r'''
ORDER_COLUMNS = {"title": "title", "price": "price"}
TABLE_NAME = "items"


@router.get("/a")
def allowlist(order_by: str, db=Depends(get_db)):
    return db.execute(text(f"SELECT * FROM items ORDER BY {ORDER_COLUMNS[order_by]}")).all()


@router.get("/b")
def bound(q: str, db=Depends(get_db)):
    return db.execute(text("SELECT * FROM items WHERE title LIKE :q"), {"q": f"%{q}%"}).all()


@router.get("/c")
def module_const(db=Depends(get_db)):
    return db.execute(text(f"SELECT * FROM {TABLE_NAME}")).all()


@router.get("/d")
def orm(q: str, db=Depends(get_db)):
    return db.query(Item).filter(Item.title == q).all()


@router.get("/e")
def literal_column(col: Literal["title", "price"], db=Depends(get_db)):
    return db.execute(text(f"SELECT {col} FROM items")).all()
'''

SQL_INT = r'''
@router.get("/books/{book_id}")
def get_book(book_id: int, db=Depends(get_db)):
    return db.execute(text(f"SELECT * FROM books WHERE id = {book_id}")).first()
'''

PATH_TP = r'''
FILES_DIR = Path("data/files")
FILES_DIR_STR = "data/files"


@router.get("/files")
def download_vulnerable(name: str):
    return FileResponse(FILES_DIR / name)


@router.get("/files2")
def download_startswith_vulnerable(name: str):
    path = os.path.join(FILES_DIR_STR, name)
    if not path.startswith(FILES_DIR_STR):
        raise HTTPException(status_code=404)
    return FileResponse(path)
'''

PATH_FP = r'''
FILES_DIR = Path("data/files")
STATIC_DIR = Path("static")


@router.get("/a")
def resolved(name: str):
    path = (FILES_DIR / name).resolve()
    if not path.is_relative_to(FILES_DIR.resolve()):
        raise HTTPException(status_code=404)
    return FileResponse(path)


@router.get("/b")
def const_path():
    return FileResponse(STATIC_DIR / "index.html")


@router.get("/c")
def by_int(file_id: int):
    return FileResponse(FILES_DIR / f"{file_id}.txt")


@router.get("/d")
def cleaned(name: str):
    return FileResponse(FILES_DIR / os.path.basename(name))
'''

PATH_UPLOAD = r'''
UPLOAD = Path("uploads")


@router.post("/up")
async def save_upload(file: UploadFile = File(...)):
    data = await file.read()
    with open(UPLOAD / file.filename, "wb") as f:
        f.write(data)
'''

XSS_TP = r'''
@router.get("/h", response_class=HTMLResponse)
def hello_raw(name: str):
    return HTMLResponse(f"<h1>안녕하세요 {name}</h1>")
'''

XSS_FP = r'''
@router.get("/a", response_class=HTMLResponse)
def hello_escaped(name: str):
    return HTMLResponse(f"<h1>안녕하세요 {html.escape(name)}</h1>")


@router.get("/b", response_class=HTMLResponse)
def static_page():
    return HTMLResponse("<h1>정적</h1>")


@router.get("/c")
def as_json(name: str):
    return JSONResponse({"name": name})


@router.get("/d", response_class=HTMLResponse)
def from_file():
    return HTMLResponse(open("index.html").read())
'''

UPLOADS = r'''
SUFFIX_ALLOW = {".png"}
MAX_BYTES = 1024
UPLOAD_DIR = Path("uploads")


@router.post("/u1")
async def upload_none(file: UploadFile = File(...)):
    data = await file.read()
    with open(UPLOAD_DIR / uuid.uuid4().hex, "wb") as f:
        f.write(data)


@router.post("/u2")
async def upload_ext_only(file: UploadFile = File(...)):
    if Path(file.filename).suffix.lower() not in SUFFIX_ALLOW:
        raise HTTPException(status_code=400)
    data = await file.read()
    with open(UPLOAD_DIR / uuid.uuid4().hex, "wb") as f:
        f.write(data)


@router.post("/u3")
async def upload_all(file: UploadFile = File(...)):
    if Path(file.filename).suffix.lower() not in SUFFIX_ALLOW:
        raise HTTPException(status_code=400)
    data = await file.read(MAX_BYTES + 1)
    if len(data) > MAX_BYTES:
        raise HTTPException(status_code=413)
    if not data.startswith(b"\x89PNG\r\n\x1a\n"):
        raise HTTPException(status_code=400)
    with open(UPLOAD_DIR / uuid.uuid4().hex, "wb") as f:
        f.write(data)


@router.post("/u4")
async def upload_ct_only(file: UploadFile = File(...)):
    if file.content_type != "image/png":
        raise HTTPException(status_code=400)
    data = await file.read()
    with open(UPLOAD_DIR / uuid.uuid4().hex, "wb") as f:
        f.write(data)
'''

CMD_TP = r'''
@router.get("/ping")
def ping(host: str):
    os.system(f"ping -c 1 {host}")


@router.get("/echo")
def echo(text: str):
    subprocess.run(f"echo {text}", shell=True)
'''

CMD_FP = r'''
@router.get("/a")
def list_arg(host: str):
    subprocess.run(["ping", "-c", "1", host], check=False, capture_output=True, timeout=5)


@router.get("/b")
def const_system():
    os.system("clear")


@router.get("/c")
def quoted(text: str):
    os.system("echo " + shlex.quote(text))
'''

CMD_CONST = r'''
def list_dir():
    subprocess.run("ls -la", shell=True)
'''

AUTHZ_A = r'''
@router.get("/documents/{doc_id}")
def read_doc(doc_id: int, user=Depends(get_current_user), db=Depends(get_db)):
    return db.get(Document, doc_id)


@router.get("/mine/{doc_id}")
def read_mine(doc_id: int, user=Depends(get_current_user), db=Depends(get_db)):
    doc = db.get(Document, doc_id)
    if doc is None or doc.owner_id != user.id:
        raise HTTPException(status_code=404)
    return doc


@router.get("/admin/{doc_id}")
def read_admin(doc_id: int, admin=Depends(require_admin), db=Depends(get_db)):
    return db.get(Document, doc_id)
'''

AUTHZ_B = r'''
@router.get("/o403/{doc_id}")
def owner_403(doc_id: int, user=Depends(get_current_user), db=Depends(get_db)):
    doc = db.get(Document, doc_id)
    if doc.owner_id != user.id:
        raise HTTPException(status_code=403, detail="남의 문서")
    return doc


@router.get("/o404/{doc_id}")
def owner_404(doc_id: int, user=Depends(get_current_user), db=Depends(get_db)):
    doc = db.get(Document, doc_id)
    if doc.owner_id != user.id:
        raise HTTPException(status_code=404)
    return doc


@router.get("/role403/{doc_id}")
def role_403(doc_id: int, user=Depends(get_current_user), db=Depends(get_db)):
    if user.role != "admin":
        raise HTTPException(status_code=403)
    return db.get(Document, doc_id)
'''

PW_TP = r'''
from passlib.context import CryptContext
from sqlalchemy import Column, Integer, String
from sqlalchemy.orm import declarative_base

Base = declarative_base()
pwd_context = CryptContext(schemes=["plaintext"])


class Account(Base):
    __tablename__ = "accounts"
    id = Column(Integer, primary_key=True)
    password = Column(String)


@router.post("/m")
def hash_md5(payload: Credentials):
    digest = hashlib.md5(payload.password.encode()).hexdigest()
    return {"d": digest}


@router.post("/s")
def hash_sha256(payload: Credentials):
    digest = hashlib.sha256(payload.password.encode()).hexdigest()
    return {"d": digest}


@router.post("/c")
def compare_plain(form: Credentials, db=Depends(get_db)):
    user = db.query(Account).first()
    return user.password == form.password


@router.post("/p")
def store_plain(payload: Credentials, db=Depends(get_db)):
    db.add(Account(email=payload.email, password=payload.password))
    db.commit()


@router.post("/h")
def store_named_hashed(payload: Credentials, db=Depends(get_db)):
    db.add(Account(email=payload.email, hashed_password=payload.password))
    db.commit()
'''

PW_FP = r'''
from sqlalchemy import Column, Integer, String
from sqlalchemy.orm import declarative_base

Base = declarative_base()


class Account(Base):
    __tablename__ = "accounts"
    id = Column(Integer, primary_key=True)
    hashed_password = Column(String)


@router.post("/k")
def kdf(payload: Credentials):
    salt = os.urandom(16)
    return hashlib.pbkdf2_hmac("sha256", payload.password.encode(), salt, 100000)


@router.post("/v")
def check_hash(payload: Credentials, db=Depends(get_db)):
    user = db.query(Account).first()
    if not verify_password(payload.password, user.hashed_password):
        raise HTTPException(status_code=401)


def same_hash(a: str, b: str):
    return hmac.compare_digest(a, b)


@router.post("/r")
def store_hashed(payload: Credentials, db=Depends(get_db)):
    db.add(Account(email=payload.email, hashed_password=hash_password(payload.password)))
    db.commit()
'''

HARD_TP = {
    "app/auth_jwt.py": r'''
import jwt


def make(payload: dict):
    return jwt.encode(payload, "FAKE-jwt-signing-key", algorithm="HS256")
''',
    # 명세 예시는 "abc" 이지만 기존 _is_placeholder_secret(4글자 미만은 자리표시자) 를 재사용하므로 4글자 이상 값을 씁니다(HANDOFF 질문 참고).
    "app/settings.py": r'''
from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    secret_key: str = "FAKE-settings-secret"
''',
    "alembic.ini": "[alembic]\nscript_location = alembic\nsqlalchemy.url = postgresql://u:FAKE-pw@h/db\n",
}

HARD_FP = {
    "app/auth_jwt.py": r'''
import jwt


def make(payload: dict, settings):
    return jwt.encode(payload, settings.key, algorithm="HS256")
''',
    "alembic.ini": "[alembic]\nscript_location = alembic\nsqlalchemy.url = ${DB_URL}\n",
}

RATE = r'''
@router.post("/login")
def do_login(payload: Credentials, db=Depends(get_db)):
    user = db.query(User).filter(User.email == payload.email).first()
    if user is None or not verify_password(payload.password, user.hashed_password):
        raise HTTPException(status_code=401)
    return {"access_token": "FAKE-token"}


@router.post("/login-guarded")
def guarded_login(payload: Credentials, request: Request, db=Depends(get_db)):
    login_guard.check_allowed(db, payload.email, request.client.host)
    user = db.query(User).filter(User.email == payload.email).first()
    if user is None or not verify_password(payload.password, user.hashed_password):
        raise HTTPException(status_code=401)
    return {"access_token": "FAKE-token"}


@router.post("/login-limited")
@limiter.limit("5/minute")
def limited_login(request: Request, payload: Credentials, db=Depends(get_db)):
    user = db.query(User).filter(User.email == payload.email).first()
    if user is None or not verify_password(payload.password, user.hashed_password):
        raise HTTPException(status_code=401)
    return {"access_token": "FAKE-token"}


def enforce(key: str):
    if key in BLOCKED:
        raise HTTPException(status_code=429)


@router.post("/signin")
def sign_in(payload: Credentials, db=Depends(get_db)):
    enforce(payload.email)
    user = db.query(User).filter(User.email == payload.email).first()
    if user is None or not verify_password(payload.password, user.hashed_password):
        raise HTTPException(status_code=401)
    return {"access_token": "FAKE-token"}
'''

XFF = r'''
def check_allowed(key: str) -> None:
    return None


@router.get("/a")
def xff_used(request: Request):
    ip = request.headers.get("x-forwarded-for")
    check_allowed(ip)


@router.get("/b")
def xff_log_only(request: Request):
    xff = request.headers.get("x-forwarded-for")
    logger.info("forwarded=%s", xff)


@router.get("/c")
def client_host(request: Request):
    check_allowed(request.client.host)
'''

ERR_TP = r'''
from fastapi import FastAPI
import traceback

app = FastAPI(debug=True)


@router.get("/d1")
def leak_str(a: int, b: int):
    try:
        return {"r": a / b}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/d2")
def leak_trace(a: int, b: int):
    try:
        return {"r": a / b}
    except Exception as e:
        return JSONResponse(status_code=500, content={"trace": traceback.format_exc()})


@router.get("/debug/settings")
def show_settings():
    return {"env": dict(os.environ)}


def stop_here():
    breakpoint()
'''

ERR_FP = r'''
@router.get("/d1")
def safe_divide(a: int, b: int):
    try:
        return {"r": a / b}
    except Exception as e:
        logger.exception("failed")
        return JSONResponse(status_code=500, content={"code": "internal_error", "message": "처리하지 못했습니다."})


@router.get("/books/debug")
def books_debug(expr: str = "1+1"):
    return {"result": eval(expr)}
'''

DANGER = r'''
import os
import jwt
from fastapi import APIRouter, FastAPI
from fastapi.responses import FileResponse

router = APIRouter()
app = FastAPI(debug=True)


@router.get("/x")
def bad(name: str):
    os.system(f"echo {name}")
    breakpoint()
    jwt.encode({"a": 1}, "FAKE-test-signing-key", algorithm="HS256")
    return FileResponse(BASE / name)
'''

NEW_IDS = {"SEC-010", "SEC-011", "SEC-012", "SEC-013", "SEC-014", "SEC-015", "SEC-016", "SEC-017", "SEC-019"}
BASE_KEYS = {"id", "severity", "category", "title", "file", "line", "snippet", "risk", "fix"}
LESSON = {  # day5.md §1 표
    "SEC-001": "P33", "SEC-002": "P33", "SEC-003": "P30", "SEC-004": "P31", "SEC-005": None, "SEC-006": "P35",
    "SEC-008": "P33", "SEC-010": "P30", "SEC-011": "P31", "SEC-012": "P31", "SEC-013": "P31", "SEC-014": "P32",
    "SEC-015": "P33", "SEC-016": "P34", "SEC-017": "P35", "SEC-019": "P34",
}
CONFIRMED = {"SEC-001", "SEC-002", "SEC-005", "SEC-008"}


class KisaRuleTests(unittest.TestCase):
    def audit(self, files: dict[str, str]) -> dict:
        td = tempfile.TemporaryDirectory()
        self.addCleanup(td.cleanup)
        root = Path(td.name)
        for rel, content in files.items():
            p = root / rel
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(content, encoding="utf-8")
        return audit_engine.run_audit(root)

    def one(self, code: str) -> dict:
        return self.audit({"app/routes.py": HEAD + code})

    @staticmethod
    def got(res: dict, *ids: str, file: str | None = None) -> list[tuple[str, str, str]]:
        return sorted((f["id"], f["severity"], f["func"]) for f in res["findings"]
                      if f["id"] in ids and (file is None or f["file"] == file))

    def test_fixture_snippets_are_valid_python(self):
        # run_audit 은 문법 오류 파일을 조용히 건너뛰므로, 오타로 "0건"이 우연히 통과하지 않게 먼저 확인합니다.
        snippets = [SQL_TP, SQL_FP, SQL_INT, PATH_TP, PATH_FP, PATH_UPLOAD, XSS_TP, XSS_FP, UPLOADS, CMD_TP, CMD_FP,
                    CMD_CONST, AUTH + AUTHZ_A + AUTHZ_B, PW_TP, PW_FP, RATE, XFF, ERR_TP, ERR_FP]
        for code in snippets:
            ast.parse(HEAD + code)
        for code in [DANGER, *[v for k, v in {**HARD_TP, **HARD_FP}.items() if k.endswith(".py")]]:
            ast.parse(code)

    def test_case01_sec003_true_positives(self):
        self.assertEqual(self.got(self.one(SQL_TP), "SEC-003"),
                         sorted([("SEC-003", "CRITICAL", "direct"), ("SEC-003", "HIGH", "indirect"),
                                 ("SEC-003", "HIGH", "sort_by")]))

    def test_case02_sec003_false_positives(self):
        self.assertEqual(self.got(self.one(SQL_FP), "SEC-003"), [])

    def test_case03_sec003_int_path_param_stays_critical(self):
        self.assertEqual(self.got(self.one(SQL_INT), "SEC-003"), [("SEC-003", "CRITICAL", "get_book")])

    def test_case04_sec010_true_positives(self):
        self.assertEqual(self.got(self.one(PATH_TP), "SEC-010"),
                         [("SEC-010", "HIGH", "download_startswith_vulnerable"), ("SEC-010", "HIGH", "download_vulnerable")])

    def test_case05_sec010_false_positives(self):
        self.assertEqual(self.got(self.one(PATH_FP), "SEC-010"), [])

    def test_case06_sec010_upload_filename_attribute(self):
        self.assertEqual(self.got(self.one(PATH_UPLOAD), "SEC-010"), [("SEC-010", "HIGH", "save_upload")])

    def test_case07_sec011_xss(self):
        self.assertEqual(self.got(self.one(XSS_TP), "SEC-011"), [("SEC-011", "HIGH", "hello_raw")])
        self.assertEqual(self.got(self.one(XSS_FP), "SEC-011"), [])

    def test_case08_sec012_upload_validation(self):
        self.assertEqual(self.got(self.one(UPLOADS), "SEC-012"),
                         sorted([("SEC-012", "HIGH", "upload_none"), ("SEC-012", "MEDIUM", "upload_ext_only"),
                                 ("SEC-012", "HIGH", "upload_ct_only")]))

    def test_case09_sec013_no_duplicate_sec004_on_same_line(self):
        res = self.one(CMD_TP)
        self.assertEqual(self.got(res, "SEC-013"), [("SEC-013", "CRITICAL", "echo"), ("SEC-013", "CRITICAL", "ping")])
        lines13 = {(f["file"], f["line"]) for f in res["findings"] if f["id"] == "SEC-013"}
        lines04 = {(f["file"], f["line"]) for f in res["findings"] if f["id"] == "SEC-004"}
        self.assertEqual(lines13 & lines04, set())

    def test_case10_sec013_false_positives(self):
        self.assertEqual(self.got(self.one(CMD_FP), "SEC-013"), [])

    def test_case11_constant_shell_true_is_only_sec004(self):
        res = self.one(CMD_CONST)
        self.assertEqual(self.got(res, "SEC-004"), [("SEC-004", "HIGH", "list_dir")])
        self.assertEqual(self.got(res, "SEC-013"), [])

    def test_case12_sec014_missing_owner_check(self):
        self.assertEqual(self.got(self.one(AUTH + AUTHZ_A), "SEC-014"), [("SEC-014", "HIGH", "read_doc")])

    def test_case13_sec014_403_vs_404(self):
        self.assertEqual(self.got(self.one(AUTH + AUTHZ_B), "SEC-014"), [("SEC-014", "LOW", "owner_403")])

    def test_case14_sec015_password_handling(self):
        self.assertEqual(self.got(self.one(PW_TP), "SEC-015"),
                         sorted([("SEC-015", "HIGH", "hash_md5"), ("SEC-015", "MEDIUM", "hash_sha256"),
                                 ("SEC-015", "HIGH", "compare_plain"), ("SEC-015", "HIGH", "store_plain"),
                                 ("SEC-015", "HIGH", "store_named_hashed"), ("SEC-015", "HIGH", ""),
                                 ("SEC-015", "LOW", "")]))

    def test_case15_sec015_false_positives(self):
        self.assertEqual(self.got(self.one(PW_FP), "SEC-015"), [])

    def test_case16_sec001_hardcoded_secret_extensions(self):
        res = self.audit(HARD_TP)
        self.assertEqual(self.got(res, "SEC-001"), [("SEC-001", "CRITICAL", ""), ("SEC-001", "CRITICAL", ""),
                                                    ("SEC-001", "CRITICAL", "make")])
        self.assertEqual({f["file"] for f in res["findings"] if f["id"] == "SEC-001"},
                         {"app/auth_jwt.py", "app/settings.py", "alembic.ini"})
        self.assertTrue(all("FAKE-" not in f["snippet"] for f in res["findings"] if f["id"] in ("SEC-001", "SEC-002")))
        self.assertEqual(self.got(self.audit(HARD_FP), "SEC-001"), [])

    def test_case17_sec016_login_rate_limit(self):
        res = self.one(RATE)
        self.assertEqual(self.got(res, "SEC-016"), [("SEC-016", "MEDIUM", "do_login")])
        what = next(f["what"] for f in res["findings"] if f["id"] == "SEC-016")
        self.assertIn("X-Forwarded-For", what)
        self.assertIn("request.client.host", what)

    def test_case18_sec019_x_forwarded_for(self):
        self.assertEqual(self.got(self.one(XFF), "SEC-019"), [("SEC-019", "MEDIUM", "xff_used")])

    def test_case19_sec017_error_exposure(self):
        res = self.one(ERR_TP)
        self.assertEqual(self.got(res, "SEC-017"),
                         sorted([("SEC-017", "HIGH", ""), ("SEC-017", "MEDIUM", "leak_str"), ("SEC-017", "HIGH", "leak_trace"),
                                 ("SEC-017", "HIGH", "show_settings"), ("SEC-017", "MEDIUM", "stop_here")]))
        self.assertEqual(self.got(self.one(ERR_FP), "SEC-017"), [])

    def test_case20_test_files_are_excluded(self):
        excluded = ["tests/helpers.py", "test/util.py", "app/test_routes.py", "app/routes_test.py", "conftest.py"]
        res = self.audit({**{rel: DANGER for rel in excluded}, "app/routes.py": DANGER})
        new_ids = NEW_IDS | {"SEC-001"}
        self.assertEqual([(f["id"], f["file"]) for f in res["findings"] if f["id"] in new_ids and f["file"] in excluded], [])
        # 대조군: 같은 코드가 일반 파일에서는 잡혀야 이 테스트가 의미가 있습니다.
        control = {f["id"] for f in res["findings"] if f["file"] == "app/routes.py"}
        self.assertTrue({"SEC-001", "SEC-010", "SEC-013", "SEC-017"} <= control, control)

    def test_case21_syntax_error_file_is_skipped(self):
        res = self.audit({"app/routes.py": HEAD + CMD_TP, "app/broken.py": "def oops(:\n    pass\n"})
        self.assertEqual(self.got(res, "SEC-013", file="app/routes.py"),
                         [("SEC-013", "CRITICAL", "echo"), ("SEC-013", "CRITICAL", "ping")])
        self.assertEqual([f for f in res["findings"] if f["file"] == "app/broken.py"], [])

    def test_kisa_parse_recursion_error_keeps_existing_findings(self):
        td = tempfile.TemporaryDirectory()
        self.addCleanup(td.cleanup)
        root = Path(td.name)
        (root / ".env").write_text("VALUE=FAKE-demo\n", encoding="utf-8")
        (root / "app").mkdir()
        (root / "app" / "routes.py").write_text("value = 1\n", encoding="utf-8")
        original_run_rules = audit_rules_kisa.run_rules

        def run_rules_with_parse_failure(*args):
            with mock.patch("audit_rules_kisa.ast.parse", side_effect=RecursionError("FAKE parser depth")):
                return original_run_rules(*args)

        with mock.patch("audit_rules_kisa.run_rules", side_effect=run_rules_with_parse_failure):
            res = audit_engine.run_audit(root)
        self.assertTrue(any(f["id"] == "SEC-008" for f in res["findings"]))
        self.assertNotIn("warnings", res)

    def test_run_rules_exception_discards_partial_new_findings(self):
        td = tempfile.TemporaryDirectory()
        self.addCleanup(td.cleanup)
        root = Path(td.name)
        (root / ".env").write_text("VALUE=FAKE-demo\n", encoding="utf-8")

        def fail_after_finding(root, proj, add_finding):
            add_finding("SEC-014", "LOW", "SECURITY", "FAKE 새 규칙", "app.py", 1, "", "", "")
            raise RuntimeError("FAKE rule failure")

        with mock.patch("audit_rules_kisa.run_rules", side_effect=fail_after_finding):
            res = audit_engine.run_audit(root)
        self.assertEqual([f["id"] for f in res["findings"]], ["SEC-008"])
        self.assertNotIn("warnings", res)

    def everything(self) -> dict:
        files = {
            "app/sqli.py": HEAD + SQL_TP, "app/files.py": HEAD + PATH_TP, "app/up.py": HEAD + UPLOADS,
            "app/pages.py": HEAD + XSS_TP, "app/system.py": HEAD + CMD_TP, "app/docs.py": HEAD + AUTH + AUTHZ_A + AUTHZ_B,
            "app/pw.py": HEAD + PW_TP, "app/rate.py": HEAD + RATE, "app/xff.py": HEAD + XFF, "app/err.py": HEAD + ERR_TP,
        }
        return self.audit({**files, **HARD_TP})

    def test_case22_finding_keys_and_metadata(self):
        res = self.everything()
        self.assertTrue({f["id"] for f in res["findings"]} >= NEW_IDS | {"SEC-001", "SEC-003"})
        for f in res["findings"]:
            self.assertTrue((BASE_KEYS | {"what", "lesson", "verdict", "func"}) <= set(f), f["id"])
            if f["id"] in LESSON:
                self.assertEqual(f["lesson"], LESSON[f["id"]], f["id"])
                self.assertEqual(f["verdict"], "confirmed" if f["id"] in CONFIRMED else "suspected", f["id"])
            elif f["id"].startswith(("DB-", "DES-")):
                self.assertIsNone(f["lesson"])
                self.assertEqual(f["verdict"], "suspected")
            if f["id"] in NEW_IDS:
                self.assertTrue(f["what"].strip(), f["id"])
        sql_high = [f for f in res["findings"] if f["id"] == "SEC-003" and f["severity"] == "HIGH"]
        self.assertTrue(sql_high)
        for finding in sql_high:
            self.assertTrue(finding["what"].strip())
        extension_titles = ("JWT 서명 키가", "민감 시크릿 하드코딩", "DB 접속 주소")
        fix_examples = [f for f in res["findings"] if f["id"] in NEW_IDS and f["id"] != "SEC-003"]
        fix_examples += sql_high
        fix_examples += [f for f in res["findings"] if f["id"] == "SEC-001" and f["title"].startswith(extension_titles)]
        for finding in fix_examples:
            explanation, separator, code = finding["fix"].partition("\n")
            self.assertTrue(explanation.strip(), finding["id"])
            self.assertTrue(separator and code.strip(), finding["id"])
            self.assertLessEqual(len(code.splitlines()), 2, finding["id"])

    def test_case23_top_level_shape(self):
        res = self.everything()
        for key in ("score", "grade", "total", "by_severity", "by_category", "findings", "by_lesson", "suspected"):
            self.assertIn(key, res)
        fs = res["findings"]
        self.assertEqual(res["total"], len(fs))
        self.assertEqual(res["by_lesson"], {lesson: sum(1 for f in fs if f["lesson"] == lesson)
                                            for lesson in {f["lesson"] for f in fs if f["lesson"]}})
        self.assertEqual(res["suspected"], sum(1 for f in fs if f["verdict"] == "suspected"))
        self.assertEqual(set(res["by_severity"]), {"CRITICAL", "HIGH", "MEDIUM", "LOW"})
        self.assertEqual(sum(res["by_severity"].values()), len(fs))
        weights = {"CRITICAL": 20, "HIGH": 12, "MEDIUM": 6, "LOW": 2}
        expected_penalty = sum(
            weights[f["severity"]] if f["verdict"] == "confirmed" else weights[f["severity"]] // 2
            for f in fs
        )
        self.assertEqual(res["score"], max(0, 100 - min(100, expected_penalty)))


if __name__ == "__main__":
    unittest.main()
