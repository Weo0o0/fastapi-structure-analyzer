# 학습용 취약 예제 — 실제 배포 금지
# 이 파일의 *_vulnerable 함수는 일부러 취약하게 만든 것입니다. 분석기(진단)가 잡아내는지 보기 위한 예제이며 서버로 띄워 외부에 공개하지 마세요.
"""*_safe 라우트가 정말 안전한지 증명합니다. 취약 라우트는 절대 호출하지 않습니다."""
import subprocess
from pathlib import Path

from sqlalchemy import text

from app.models import Item, Loan, SafeLoan, User
from app.routers import files, system

PNG = b"\x89PNG\r\n\x1a\n" + b"FAKE-png-body"
ALICE = {"Authorization": "Bearer FAKE-token-alice"}
BOB = {"Authorization": "Bearer FAKE-token-bob"}
ADMIN = {"Authorization": "Bearer FAKE-token-admin"}


def test_sql_bound_search_exposes_nothing(client):
    r = client.get("/sqli/search-bound-safe", params={"q": "' OR '1'='1"})
    assert r.status_code == 200
    assert r.json() == []


def test_sql_allowlist_sort(client, db_session):
    ok = client.get("/sqli/sort-allowlist-safe", params={"order_by": "price"})
    assert ok.status_code == 200
    assert [i["price"] for i in ok.json()] == [500, 1000, 2500]
    bad = client.get("/sqli/sort-allowlist-safe", params={"order_by": "price;DROP TABLE items"})
    assert bad.status_code in (400, 422)
    assert db_session.execute(text("SELECT count(*) FROM items")).scalar() == 3


def test_download_reads_data_file(client):
    r = client.get("/files/download-safe", params={"name": "hello.txt"})
    assert r.status_code == 200
    assert r.text == "FAKE 샘플 파일입니다."


def test_download_blocks_traversal(client):
    r = client.get("/files/download-safe", params={"name": "../README.md"})
    assert r.status_code == 404
    assert "학습용 취약 예제" not in r.text  # 샘플 폴더의 README.md 가 실제로 있어도 새어 나가지 않음


def test_upload_accepts_real_png(client, tmp_path):
    r = client.post("/files/upload-safe", files={"file": ("a.png", PNG, "image/png")})
    assert r.status_code == 201
    assert (tmp_path / r.json()["saved"]).read_bytes() == PNG


def test_upload_rejects_text_named_png(client, tmp_path):
    r = client.post("/files/upload-safe", files={"file": ("a.png", b"not an image", "image/png")})
    assert r.status_code == 400
    assert list(tmp_path.iterdir()) == []


def test_upload_rejects_too_large(client, tmp_path):
    big = PNG + b"0" * files.MAX_UPLOAD_BYTES
    r = client.post("/files/upload-safe", files={"file": ("a.png", big, "image/png")})
    assert r.status_code == 413
    assert list(tmp_path.iterdir()) == []


def test_hello_escapes_html(client):
    r = client.get("/pages/hello-safe", params={"name": "<script>alert(1)</script>"})
    assert "<script>" not in r.text
    assert "&lt;script&gt;" in r.text


def test_ping_rejects_shell_text_and_runs_nothing(client, monkeypatch):
    calls = []
    monkeypatch.setattr(system.subprocess, "run", lambda *a, **k: calls.append(a))
    monkeypatch.setattr(system.os, "system", lambda *a: calls.append(a))
    r = client.get("/system/ping-safe", params={"host": "1.2.3.4; ls"})
    assert r.status_code == 400
    assert calls == []


def test_ping_valid_ip_uses_list_argv_without_shell(client, monkeypatch):
    seen = {}

    def fake_run(argv, **kwargs):
        seen.update(argv=argv, kwargs=kwargs)
        return subprocess.CompletedProcess(argv, 0)

    monkeypatch.setattr(system.subprocess, "run", fake_run)
    r = client.get("/system/ping-safe", params={"host": "1.2.3.4"})
    assert r.status_code == 200
    assert seen["argv"] == ["ping", "-c", "1", "1.2.3.4"]
    assert "shell" not in seen["kwargs"]


def test_document_other_users_gets_404_not_403(client):
    assert client.get("/documents/1/safe", headers=ALICE).status_code == 200
    assert client.get("/documents/1/safe", headers=BOB).status_code == 404


def test_admin_list_is_403_for_user_and_200_for_admin(client):
    assert client.get("/documents/all-admin-safe", headers=ALICE).status_code == 403
    r = client.get("/documents/all-admin-safe", headers=ADMIN)
    assert r.status_code == 200
    assert len(r.json()) == 2


def test_register_stores_salted_hash(client, db_session):
    r = client.post("/auth/register-safe", json={"email": "carol@example.com", "password": "FAKE-carol-pw"})
    assert r.status_code == 201
    stored = db_session.query(User).filter(User.email == "carol@example.com").one().password
    assert stored != "FAKE-carol-pw"
    salt, digest = stored.split("$")
    assert len(bytes.fromhex(salt)) == 16 and len(bytes.fromhex(digest)) == 32


def test_login_locks_out_after_five_failures(client):
    wrong = {"email": "alice@example.com", "password": "FAKE-wrong-pw"}
    codes = [client.post("/auth/login-safe", json=wrong) for _ in range(6)]
    assert [r.status_code for r in codes] == [401] * 5 + [429]
    assert codes[-1].headers["Retry-After"] == "60"


def test_login_works_with_right_password(client):
    r = client.post("/auth/login-safe", json={"email": "alice@example.com", "password": "FAKE-alice-pw"})
    assert r.status_code == 200
    assert r.json()["access_token"] == "FAKE-token-1"


def test_divide_error_hides_internals(client):
    r = client.get("/errors/divide-safe", params={"a": 1, "b": 0})
    assert r.status_code == 500
    for leaked in ("division by zero", "Traceback", ".py"):
        assert leaked not in r.text
    assert r.json()["request_id"]


def test_reserve_item_safe_stops_at_zero(client, db_session):
    """순차 호출 기능 테스트(SQLite는 동시성을 증명하지 못함): 재고 1개일 때 첫 요청 200, 두 번째 409, 재고 0 유지."""
    item = db_session.get(Item, 1)
    item.stock = 1
    db_session.commit()
    first = client.post("/race/items/1/reserve-safe")
    second = client.post("/race/items/1/reserve-safe")
    assert first.status_code == 200 and first.json() == {"stock": 0}
    assert second.status_code == 409
    db_session.expire_all()
    assert db_session.get(Item, 1).stock == 0


def test_reserve_item_lock_safe_stops_at_zero(client, db_session):
    """순차 호출 기능 테스트(SQLite는 FOR UPDATE를 무시하므로 동시성 증명이 아님): 재고 1개일 때 200→409, 재고 0 유지."""
    item = db_session.get(Item, 1)
    item.stock = 1
    db_session.commit()
    first = client.post("/race/items/1/reserve-lock-safe")
    second = client.post("/race/items/1/reserve-lock-safe")
    assert first.status_code == 200 and first.json() == {"stock": 0}
    assert second.status_code == 409
    db_session.expire_all()
    assert db_session.get(Item, 1).stock == 0


def test_loan_book_safe_blocks_duplicate_active_loan(client, db_session):
    """순차 호출 기능 테스트(동시성 증명이 아님): 같은 책 두 번째 대출은 409이며 SafeLoan 행은 1개만 남음."""
    first = client.post("/race/loans/book-safe", params={"item_id": 1, "user_id": 1})
    second = client.post("/race/loans/book-safe", params={"item_id": 1, "user_id": 2})
    assert first.status_code == 200
    assert second.status_code == 409
    assert db_session.query(SafeLoan).filter(SafeLoan.item_id == 1).count() == 1


def test_loan_limit_safe_rejects_over_limit(client, db_session):
    """순차 호출 기능 테스트(SQLite는 FOR UPDATE를 무시하므로 동시성 증명이 아님): 한도(2권) 초과 시 409."""
    r1 = client.post("/race/loans/limit-safe", params={"user_id": 1, "item_id": 1})
    r2 = client.post("/race/loans/limit-safe", params={"user_id": 1, "item_id": 2})
    r3 = client.post("/race/loans/limit-safe", params={"user_id": 1, "item_id": 3})
    assert [r1.status_code, r2.status_code, r3.status_code] == [200, 200, 409]
    assert db_session.query(Loan).filter(Loan.user_id == 1).count() == 2


def test_no_test_calls_a_vulnerable_route():
    needle = "-vulner" "able"  # 이 문자열 자체가 검사에 걸리지 않게 둘로 나눔
    for path in Path(__file__).parent.glob("*.py"):
        assert needle not in path.read_text(encoding="utf-8"), path.name
