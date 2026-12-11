import os
import shlex
import subprocess

from fastapi import FastAPI, Request

app = FastAPI()


def build_cmd(name):
    return "echo " + name


@app.post("/run1")
async def run1(request: Request):
    data = await request.json()
    cmd = data["cmd"]
    out = subprocess.run(cmd, shell=True, capture_output=True, text=True)
    return {"out": out.stdout}


@app.post("/run2")
async def run2(request: Request):
    data = await request.json()
    out = subprocess.run(f"ls {data['d']}", shell=True)
    return {"out": out.stdout}


@app.get("/run3")
def run3(name: str):
    subprocess.Popen("echo " + name, shell=True)
    return {}


@app.get("/run4")
def run4(name: str):
    cmd = build_cmd(name)
    subprocess.run(cmd, shell=True)
    return {}


@app.post("/run5")
async def run5(request: Request):
    body = await request.json()
    os.system("tar " + body["file"])
    return {}


@app.get("/ok1")
def ok1():
    subprocess.run("ls -la", shell=True)
    subprocess.run(["ls", "-la"])
    return {}


@app.get("/ok2")
def ok2(name: str):
    subprocess.run(f"echo {shlex.quote(name)}", shell=True)
    return {}


def get_cmd():
    return "ls"


class _S:
    CMD = "ls"


settings = _S()


@app.get("/dyn1")
def dyn1():
    subprocess.run(get_cmd(), shell=True)
    return {}


@app.get("/dyn2")
def dyn2():
    subprocess.run(settings.CMD, shell=True)
    return {}


@app.get("/dyn3")
def dyn3():
    cmd = os.environ["X"] + " run"
    subprocess.run(cmd, shell=True)
    return {}


@app.get("/dyn4")
def dyn4():
    os.system(get_cmd())
    return {}
