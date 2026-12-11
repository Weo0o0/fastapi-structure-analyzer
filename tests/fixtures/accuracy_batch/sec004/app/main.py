import os
import pickle

from fastapi import FastAPI
from sqlmodel import Session

app = FastAPI()


@app.get("/a")
def a(session: Session, expr: str):
    rows = session.exec("select 1").all()   # 안 잡혀야 함: DB 세션 메서드
    return {"v": eval(expr)}                # 잡혀야 함: 내장 eval


@app.get("/b")
def b(code: str):
    exec(code)                              # 잡혀야 함: 내장 exec
    return {}


@app.get("/c")
def c(blob: bytes):
    return pickle.loads(blob)               # 잡혀야 함: pickle.loads


@app.get("/d")
def d(db: Session):
    return db.exec("select 2").first()      # 안 잡혀야 함


def e(engine):
    return engine.eval("x")                 # 안 잡혀야 함: 속성 호출 eval
