import os
import subprocess

from fastapi.middleware.cors import CORSMiddleware


def test_a(db):
    eval("1 + 1")                                       # 테스트 폴더: 안 잡혀야 함
    os.getenv("JWT_SECRET", "weak-default")             # 안 잡혀야 함 (SEC-002)
    subprocess.run("ls", shell=True)                    # 안 잡혀야 함 (SEC-004)
    print("password", "x")                              # 안 잡혀야 함 (SEC-006)
    db.execute(f"select {1}")                           # 안 잡혀야 함 (SEC-003)
