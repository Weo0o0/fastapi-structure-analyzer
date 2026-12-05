<div align="center">

# 🗺️ FastAPI Structure Analyzer
### FastAPI 구조 분석기

**An API structure discovery tool** — see the structure of a FastAPI backend as a map, at a glance.

[한국어](README.md) · [English](README.en.md)

![Python](https://img.shields.io/badge/Python-3.10%2B-3776AB?logo=python&logoColor=white)
![FastAPI](https://img.shields.io/badge/FastAPI-0.115%2B-009688?logo=fastapi&logoColor=white)
![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)
![Local only](https://img.shields.io/badge/127.0.0.1-local%20only-informational)

![Lanes map screenshot](docs/assets/shot-lanes-map.png)

The UI itself is in Korean.

</div>

---

## 📖 About

The backend API course moved too fast for me to keep up, and studying alone still left me with **a low understanding of the structure and the code.**
On day 3 of the course, in the "Layer separation and transactions" section, it was hard to see how the code was split and to follow the functions. So many functions depended on and imported one another that, to understand what a given file did, I had to go find the file where each function's objects and variables were defined, then come back to the file I had been analyzing — that back-and-forth was hard.
So I built **a tool that lets me grasp the structure quickly and visually.** With this tool I can see, in an animation, which file has which function and where it lives, so I can grasp a feature faster than when I analyze it by hand in the editor.

Point it at a FastAPI project folder. It reads the code and answers these questions with pictures:

- 🚪 Which **file (router)** does a request **enter through?**
- 🧩 Which **schemas and logic** does it pass through?
- 🗄️ Which **DB table** does the data end up in?

👥 **Who it is for**
- Classmates taking the same course, and anyone just starting with backend / FastAPI
- Anyone who wants to **quickly** grasp the API structure of an unfamiliar backend project

---

## ⭐ Three highlight features

### 1️⃣ 🧱 Lanes map — files are laid out in 5 lanes

Server entry & config → API entrance (routers) → input/output schemas → core logic → DB tables & connection.
Pick one API and the path of the request lights up step by step. The DB ERD is on the same screen.

![Lanes map demo](docs/assets/demo-1-lanes-map.gif)

### 2️⃣ 🛡️ Security audit — find problems with one click

Hard-coded secrets, SQL built by string concatenation, `eval`, write APIs without auth, N+1 queries, and more —
each shown with **the risky code snippet, ⚠️ why it is risky, and ✅ how to fix it**, with a `file:line` link that jumps to the code.

![Security audit demo](docs/assets/demo-2-security-audit.gif)

### 3️⃣ 🔴 `--pipe` live error blink — the file that failed blinks on the map

Pipe your server log into `live_errors.py --pipe`. The log is cleaned up in the terminal, and
**the card of the file that raised a 500 blinks red on the map.** (The `logclean` log cleaner is a part of this feature.)

![--pipe live error blink demo](docs/assets/demo-3-pipe-live-blink.gif)

> 🎞️ The three GIFs were recorded by actually running the bundled sample backend (`samples/mini-library`). Paths in the terminal are shortened to `~/fastapi-structure-analyzer`.

---

## 🧰 Features at a glance

21 screen features + 4 common ones = **25 features**, plus the `logclean` log cleaner. How to use each screen 👉 **[docs/features.md](docs/features.md)** *(Korean)*

| Group | Feature | In one line |
|---|---|---|
| 🧱 Map | Lanes map · Free canvas · DB ERD | 5 lanes / free layout / table relationship diagram |
| 🧱 Map | API path trace · 🎯 Trace focus mode | Animate one endpoint's request path / step-by-step cards |
| 📁 Understanding code | File tree · File detail · 💬 Line-by-line hints | Tree + beginner-friendly explanation for every code line |
| 📁 Understanding code | 📖 Principles glossary · 🔬 Function dissection room | Learn principles with your own code / flowchart, variable changes, ORM→SQL |
| 🛡️ Deep analysis | Security / design / N+1 audit | Score and grade + risk and fix for each finding |
| 🛡️ Deep analysis | 🔐 Auth matrix · 📜 Middleware & API contracts | Public/401/403 per API · inputs, responses, status codes |
| 🛡️ Deep analysis | 🗄️ Live DB · 🌐 Outbound & tests · 🕰️ Alembic history | SQLite preview · outbound calls & coverage · migration drift |
| ⚡ Hands-on | API test sandbox | Call your local server + auto-inject JWT + compare DB before/after |
| 🔴 Live | `--pipe` error blink · 🧹 `logclean` | Blink the failing file's card / clean, mask and diagnose logs |
| 🖥️ Foundation | Integrated server · `/docs` · standalone servers · terminal summary | FastAPI server (default) / `--legacy` / `codemap.py --cli` |

---

## 🔄 How it works

```mermaid
flowchart LR
    B["🖥️ Browser UI<br/>HTML · CSS · JS"] -->|"requests such as /api/map"| M["🛡️ Local-only middleware<br/>Host · JSON checks"]
    M --> R["🚪 8 FastAPI routers<br/>devtools/studio_api/routers"]
    R --> E["🧠 Analysis engines<br/>codemap · audit · auth_matrix ..."]
    E -->|"read-only (AST)"| P[("📂 Target<br/>backend folder")]
    E -->|"JSON"| B
    L["🧹 live_errors --pipe"] -->|"POST /api/live_errors"| R
```

The UI and the analysis engines are untouched; only the "API server" layer in between is built with FastAPI. Details 👉 **[docs/architecture.md](docs/architecture.md)** *(Korean)*

---

## 🚀 Quick start

Python 3.10 or newer is required (checked on 3.13.5).

```bash
# 1) Get the repository
git clone https://github.com/Weo0o0/fastapi-structure-analyzer.git
cd fastapi-structure-analyzer

# 2) Virtual environment + dependencies (FastAPI, uvicorn)
python3 -m venv .venv && source .venv/bin/activate     # Windows: .venv\Scripts\activate
pip install -r requirements.txt

# 3) Run — with no argument it opens the bundled sample backend (samples/mini-library)
python devtools/run_studio.py
```

Open **http://127.0.0.1:8765**, the address printed in the terminal (the browser opens automatically). Stop with `Ctrl+C`.

> ℹ️ The Windows venv activation command (`.venv\Scripts\activate`) was not run in the environment used to write this document (Linux).

### Analyze your own backend project

```bash
python devtools/run_studio.py <path to your backend folder>
# e.g. python devtools/run_studio.py ../my-fastapi-app

python devtools/run_studio.py <path> -p 8800 --no-browser    # change the port, do not open the browser
```

The target code is **never executed**, only read (AST analysis). A request is sent to your local server only when you press a sandbox button.

### Run without installing anything (`--legacy`)

```bash
python devtools/run_studio.py --legacy      # standard library only (no FastAPI needed)
```

`--legacy` opens the same UI with the older `http.server`-based server (`devtools/studio_legacy.py`). `/docs` (Swagger UI) exists only in FastAPI mode.

### 📚 `/docs` — this tool's own API documentation

While running in FastAPI mode, open **http://127.0.0.1:8765/docs** to try all 20 studio API endpoints, documented in Korean. This address is also reachable **only from your own computer (127.0.0.1)**.

> ℹ️ The Swagger UI assets on the `/docs` page are loaded from a CDN on the internet, so the docs page may look blank when you are offline. The API itself works offline.

### 🧪 Run the sample backend for real (optional)

The sample `mini-library` is a learning app that **deliberately contains bad code** (`eval`, f-string SQL, a weak secret, ...) to show off the audit (all secrets are `FAKE-` dummy values). Always start it on `127.0.0.1` only.

```bash
pip install -r samples/mini-library/requirements.txt
cd samples/mini-library
uvicorn main:app --host 127.0.0.1 --port 8000
```

You can call this server from **More → API test** in the top bar. A POST request really changes `samples/mini-library/library.db` (to undo: `git checkout -- samples/mini-library/library.db`).

### 🩺 Troubleshooting

| Symptom | Cause and fix |
|---|---|
| `FastAPI 모드에 필요한 패키지가 없습니다` (missing packages, exit code 2) | Run `pip install -r requirements.txt`, or start with `--legacy`. |
| `포트 8765를 이미 다른 프로그램이 쓰고 있습니다` (port already in use) | Pick another port, e.g. `-p 8800`. The same message can also appear for about a minute right after you stop the server (seen on Linux). |
| `/docs` page is blank | Offline, the Swagger UI assets cannot be downloaded. Open it again while online. |

---

<a id="pipe"></a>

## 🔴 `--pipe` — connect live error blink

Pipe your backend server log into `live_errors.py`. The log is cleaned up in the terminal and the card of the file that failed blinks on the map.

```mermaid
sequenceDiagram
    autonumber
    participant U as 🧑 Developer
    participant S as 🚀 Your backend<br/>(uvicorn)
    participant P as 🧹 live_errors.py --pipe<br/>(logclean inside)
    participant A as 🗺️ Studio server<br/>(127.0.0.1:8765)
    participant M as 🖥️ Map UI

    U->>S: Request (e.g. GET /books/debug?expr=1/0)
    S-->>P: Log + traceback (2>&1 pipe)
    P->>P: Drop noise · mask secrets · diagnose the cause
    P-->>U: Print the cleaned log in the terminal
    P->>A: POST /api/live_errors (file:line, diagnosis)
    M->>A: GET /api/live_errors every 2 seconds
    A-->>M: Files that should blink
    M->>M: Blink that file's card 🚨
```

```bash
# Terminal 1) the studio
python devtools/run_studio.py <backend folder>

# Terminal 2) in the backend folder, run uvicorn and pipe its log
cd <backend folder>
uvicorn main:app --host 127.0.0.1 --port 8000 2>&1 | python <path to this repo>/devtools/live_errors.py --pipe --root .
```

- Set `--root` to **the folder where you started uvicorn** (where the file paths in the traceback live). That is what links an error to a map card.
- Events sent to the studio are ERROR / CRIT / SEC (security warning). WARN-level lines such as 422 are shown in the terminal only.
- Options: `--threshold 4 --window 60` (a security warning when the same IP gets 401 four or more times within 60 seconds), `--studio http://127.0.0.1:8765`
- To test only the connection, run `python devtools/live_errors.py --test-notify` while the studio is running.

### 🧹 `logclean` — log cleaner (part of `--pipe`, also usable on its own)

`devtools/logclean.py` strips the noise out of FastAPI, Uvicorn, SQLAlchemy, Alembic, Nginx, Docker and SSH logs, **masks secrets, and adds a diagnosis of the cause.** It uses only the standard library.

```bash
python devtools/logclean.py --demo                      # try it on a built-in sample log
python devtools/logclean.py error.log                   # analyze a file
uvicorn main:app 2>&1 | python devtools/logclean.py     # live pipe
python devtools/logclean.py --clip                      # analyze the clipboard
python devtools/logclean.py error.log --json            # JSON Lines output
python devtools/logclean.py error.log --mask-email      # mask e-mail addresses too
python devtools/logclean.py -s --threshold 5 --window 30   # warn on 5 hits of 401/404 within 30 s (summary of piped input)
```

| What it does | Examples |
|---|---|
| Noise removal | hides 200 OK access logs, uvicorn startup text, library frames (`site-packages`) |
| Traceback summary | the last location in your code (file:line function) + the code line; chained exceptions are merged as the "cause" |
| Secret masking | DB URI passwords, `Authorization`, `Cookie`, `X-API-Key`, JWT, `?token=` / `password=` |
| Cause diagnosis | 422 (Pydantic), 401/403/404/5xx, `no such column` (needs `alembic upgrade`), and more |
| Security warnings | bursts of 401/404 within a time window (default 60 s), `.env` / `.git` scans, SSH login failures |

![logclean --demo output](docs/assets/shot-logclean-demo.png)

*(The output text of `logclean` is in Korean.)*

---

## 🔒 Security notes

This is a **local tool for your own computer.** It is not meant to be exposed to the internet.

| Protection | Details |
|---|---|
| 🏠 Local only | The server always binds to `127.0.0.1` only (no external access). It runs without `--reload` and does not trust `X-Forwarded-*` headers. |
| 🪪 Host check | If the Host header is not `127.0.0.1` / `localhost` / `[::1]` **plus this server's port**, the answer is 403 (blocks DNS rebinding). `/docs` is included. |
| ✉️ JSON-only POST | A POST that is not `application/json` gets 415; a body over 2 MB gets 400; a missing length gets 411. |
| 📂 Path traversal blocked | Reading files outside the project folder is refused (403). `/static/` serves only allowed extensions (`.js` `.css` `.svg` `.png`) inside the `css` and `js` folders. |
| 🧪 Sandbox | Requests go only to `127.0.0.1` / `localhost` / `::1`, redirects are not followed, and the studio's own port cannot be called. |
| 🙈 Masking | Secrets in code and `.env`, and passwords in DB URIs, are shown as `[MASKED]`. The curl command shown by the sandbox also hides `Authorization` and similar headers. |

---

## 🗂️ Folder structure

```text
fastapi-structure-analyzer/
├── README.md · README.en.md          # intro (Korean / English)
├── LICENSE                           # MIT
├── requirements.txt                  # fastapi, uvicorn
├── requirements-dev.txt              # + httpx (for tests)
├── docs/                             # 📚 detailed docs
│   ├── architecture.md · features.md · learning-log.md
│   └── assets/                       # GIFs · screenshots
├── devtools/                         # 🧠 the analyzer itself
│   ├── run_studio.py                 # ▶ entry point (FastAPI by default, --legacy)
│   ├── studio_api/                   # 🆕 FastAPI server
│   │   ├── app.py · deps.py · schemas.py · security.py
│   │   └── routers/                  # 8 feature-based APIRouters
│   ├── studio_legacy.py              # standard-library http.server version (--legacy)
│   ├── codemap.py · codemap_xray.py  # map · file tree · function dissection room
│   ├── audit_engine.py · auth_matrix.py · contract_engine.py · trace_engine.py
│   ├── alembic_tracker.py · db_diff.py · outbound_coverage.py · sandbox_proxy.py
│   ├── live_errors.py · logclean.py  # 🔴 live error blink · 🧹 log cleaner
│   ├── studio_ui.py · frontend_loader.py · local_guard.py · project_root.py
│   └── frontend/                     # 🎨 index.html · css/ · js/
├── samples/mini-library/             # sample FastAPI backend for learning (all secrets are FAKE)
├── tests/                            # unittest + fixtures/tricky_project
└── FEATURES.md · CHANGELOG.md · SPLIT_PLAN.md   # feature list / change log / split plan (Korean)
```

---

## 🧪 Tests

```bash
pip install -r requirements-dev.txt                 # includes httpx for TestClient
python -m unittest discover -s tests
```

With FastAPI installed, 134 tests pass. Without FastAPI (standard library only), the FastAPI-specific tests are skipped and the rest pass. The server tests run the same checks against both the `--legacy` server and the FastAPI server.

---

## 📚 Documentation

The detailed documents are written in Korean.

| Document | Contents |
|---|---|
| 🏗️ [docs/architecture.md](docs/architecture.md) | UI → API → engine flow, folder roles, the FastAPI router map, security protections |
| 🧰 [docs/features.md](docs/features.md) | All features and how to use each screen |
| 📓 [docs/learning-log.md](docs/learning-log.md) | Why I built it, and FastAPI concepts mapped to the code of this project |
| 📋 [FEATURES.md](FEATURES.md) · [CHANGELOG.md](CHANGELOG.md) · [SPLIT_PLAN.md](SPLIT_PLAN.md) | Module / API / status table per feature · change log · split plan |

---

## 🛠️ How it was made

Planning, feature design and the direction of verification were done by me; bug fixing and refactoring were done together with AI tools.

---

## 📄 License

[MIT License](LICENSE) © 2026 Weo0o0
