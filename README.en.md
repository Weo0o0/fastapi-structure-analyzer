<div align="center">

# FastAPI Structure Analyzer

A local learning tool that reads FastAPI project structure and presents APIs, calls, and review findings without running the analyzed project.

| Summary | Read-only maps for API structure, security candidates, tests, environment variables, and logs. |
|---|---|

[한국어](README.md) · [English](README.en.md)

![Lane map screenshot](docs/assets/shot-lanes-map.png)

This image shows a screen from before Day 4.

</div>

## 1. Introduction

The analyzer uses Python AST and limited text parsing to inspect FastAPI projects. Findings are candidates for human review, not final verdicts. It never imports or executes the analyzed code.

## 2. Quick start

```bash
python -m pip install -r requirements.txt
python devtools/run_studio.py samples/mini-library --no-browser
```

Open `http://127.0.0.1:8765`. The default FastAPI server binds to loopback and does not use automatic reload. To use the standard-library server:

```bash
python devtools/run_studio.py samples/mini-library --no-browser --legacy
```

`--legacy` also binds only to `127.0.0.1`. Do not expose sample servers publicly.

### Troubleshooting

| Problem | Cause and fix |
|---|---|
| Missing packages (exit code 2) | If you see `FastAPI 모드에 필요한 패키지가 없습니다`, run `python -m pip install -r requirements.txt` or start with `--legacy`. |
| Port already in use | If you see `포트 {port}를 이미 다른 프로그램이 쓰고 있습니다`, choose another port with `-p`. |
| `/docs` looks blank offline | Swagger UI is loaded from a CDN. Open it again when online; the API itself works offline. |

## 3. Screen guide

The top area contains the **Function Lab** and a **More** menu. Its items are API Deep Dive, Audit, API Test, DB History, Errors, Glossary, Snapshot, and Changes Only.

The Function Lab tabs are **Execution order**, **How values change**, **Line by line**, **As a DB query**, and **Functions it calls** (Korean labels in the UI). The file tree option **Hide empty package files** hides empty `__init__.py` files. If the map fails to load, the screen shows a notice with a **Retry** button.

The number on a map file card or API row is how many diagnosis findings it has, and a red dot means severity High or above. Click the number to see rule IDs and lines, and use **View rule** to open the rules guide. **Diagnosis view** dims cards and rows without findings, and APIs that need no login get a **Public** mark (Korean labels in the UI).

| Modal and tabs | Available items |
|---|---|
| API Deep Dive | Auth & Authorization · Middleware & API Contract · Live DB & SQL · Outbound, Upload & Tests · Test Map · Environment Flow · Detection Gaps (Korean label: 탐지 사각지대) |
| Errors | Errors · Log Levels · Logging Config |
| Audit | Findings · Rule Catalog · Diagnosis and Remediation Report |

## 4. Feature list

| Feature | Where | Lessons | Description |
|---|---|---|---|
| Project map, ERD, call tracing | Function Lab | P23–P28 | Shows file, API, and model relationships. |
| Test map | API Deep Dive | P23–P24 | Estimates which tests call each API and surfaces gaps. |
| Environment flow | API Deep Dive | P25–P27 | Connects `.env`, Docker, Compose, CI, and code variables. |
| Detection gaps | API Deep Dive | P29–P39 | Checks per API whether logging, auth-failure handling, exception handling, and rate limiting are visible in the code. |
| Log levels and logging config | Errors modal | P28 | Inspects log events and static logging configuration. |
| KISA-style security audit | Audit | P29–P35 | Marks code patterns for review. |
| TOCTOU audit | Audit | P36 | Marks check-then-change or check-then-add race candidates. |
| Access summary and status-code locations | API Deep Dive | P5, P16–P17 | Shows each API's access level in one line and links status codes to their file and line. |
| Diagnosis and remediation report | Audit | P37–P39 | Views and exports JSON, CSV, or Markdown. |
| Rule catalog | Audit | P23–P39 | Shows all 40 rule descriptions and limits in the UI and at `/api/rules`. Suspected findings include a reason the pattern may be acceptable. |

The current OpenAPI document contains 27 API operations. See the [complete feature and API reference](docs/features.md#api-list).

## 5. Audit rules

Severity can vary by detected pattern. `Confirmed` describes a code fact; pattern-based findings are marked `Suspected`.

| Rule IDs | Name | Severity | Lesson | Verdict |
|---|---|---|---|---|
| SEC-001, SEC-002 | Hard-coded secrets and weak defaults | CRITICAL | P33 | Confirmed |
| SEC-003 | SQL injection | CRITICAL/HIGH | P30 | Suspected |
| SEC-004 | Dangerous code or command execution | HIGH | P31 | Suspected |
| SEC-005 | Inappropriate CORS configuration | HIGH/MEDIUM | — | Confirmed |
| SEC-006 | Sensitive data in logs | HIGH | P35 | Suspected |
| SEC-008 | `.env` exposed in repository | HIGH | P33 | Confirmed |
| SEC-010 | Path traversal | HIGH | P30 | Suspected |
| SEC-011 | Cross-site scripting (XSS) | HIGH | P31 | Suspected |
| SEC-012 | Unsafe file uploads | HIGH/MEDIUM | P31 | Suspected |
| SEC-013 | OS command injection | CRITICAL/HIGH | P31 | Suspected |
| SEC-014 | Inappropriate authorization | HIGH/LOW | P32 | Suspected |
| SEC-015 | Weak encryption or plaintext passwords | HIGH/MEDIUM/LOW | P33 | Suspected |
| SEC-016 | Missing login-attempt limits | MEDIUM | P34 | Suspected |
| SEC-017 | Error or debug information exposure | HIGH/MEDIUM | P35 | Suspected |
| SEC-019 | Trusting forwarded headers | MEDIUM | P34 | Suspected |
| TOC-001 | Check-then-change counter race | HIGH/MEDIUM | P36 | Suspected |
| TOC-002 | Check-then-add row race | HIGH/MEDIUM | P36 | Suspected |
| DES-001 | Unspecified response schema | HIGH | — | Suspected |
| DES-002 | Raw dict/Any input schema candidate | MEDIUM | — | Suspected |
| DES-003 | Missing list pagination | LOW | — | Suspected |
| DB-001 | DB query inside loop (N+1) | HIGH | — | Suspected |
| DB-002 | Eager loading recommendation | LOW | — | Suspected |
| DB-003 | Transaction handling candidate | HIGH | — | Suspected |
| DB-004 | DB session not released | HIGH | — | Suspected |

Environment, logging, and test checks do not affect the audit score.

| Rule IDs | Area |
|---|---|
| ENV-001 | Secret value written in a file |
| ENV-002 | Localhost used for a container service link |
| ENV-003 | Environment variable missing from configuration |
| ENV-004 | Configured variable appears unused |
| ENV-005 | Published port used between containers |
| ENV-006 | Container server address configuration |
| ENV-007 | Dependency readiness check missing |
| LOG-001 | Logging used without setup |
| LOG-002 | DEBUG level fixed in code |
| LOG-003 | print used in a router or service |
| LOG-004 | Exception swallowed |
| LOG-005 | Exception stack may be omitted |
| TST-001 | Dependency override cleanup missing |
| TST-002 | Response assertion missing |
| TST-003 | Test database isolation may be missing |

## 6. Exporting the diagnosis and remediation report

In the Audit modal, open **Diagnosis and Remediation Report** to choose a scope, download CSV or Markdown, or copy Markdown. CSV includes a UTF-8 BOM for spreadsheet compatibility. Cells that could be interpreted as formulas are prefixed with an apostrophe.

```bash
curl 'http://127.0.0.1:8765/api/diagnosis_report'
curl 'http://127.0.0.1:8765/api/diagnosis_report?format=csv&download=1' -o diagnosis.csv
curl 'http://127.0.0.1:8765/api/diagnosis_report?format=md&scope=all&download=1' -o diagnosis.md
```

## 7. Samples

`mini-library` gained tests, a Dockerfile, Compose, CI, and logging on Day 4. `docker-compose.bad-example.yml` contains intentionally incorrect configuration for analysis.

> ⚠️ `samples/vuln-demo` is intentionally vulnerable and for learning only. **Do not deploy** it or expose it publicly. Bind it only to `127.0.0.1`. See the [vuln-demo rule-to-function table](samples/vuln-demo/README.md).

## 8. Security design

The studio is limited to `127.0.0.1` and checks the Host header. POST accepts JSON only and limits bodies to 2 MB. File access uses a project-root allowlist, and sensitive values read from `.env`, YAML, Dockerfiles, and other supported files are masked. Analyzed project code is never imported or executed.

## 9. Limits and suspected findings

Pattern-based findings can be false positives and require human review. Suspected findings count for half their usual score weight, and include a reason the pattern may be acceptable. Access summaries come from static analysis; status-code entries link to the file and line where they occur. Security taint tracking follows only limited one-step flows; environment configuration parsing supports a subset of YAML. Test coverage and static logging checks are estimates. TOCTOU checks do not prove actual concurrent behavior.

## 10. Running tests

The repository suite uses `unittest`; each sample's functional tests use `pytest`. The current repository suite has 463 tests.

### Live error bridge

To see the map blink as well, start the studio first in another terminal with `python devtools/run_studio.py <backend folder>`. Terminal cleanup and saving work even when the studio is not running.

Copy only the `devtools/` folder into your project root, then run it from the **project root** (where your app folder is visible).

Windows (cmd, after activating `.venv`):

```bat
.venv\Scripts\activate
python devtools\live_errors.py --run "uvicorn app.main:app --port 8000 --reload" --root .
```

Windows (PowerShell, after activating `.venv`):

```powershell
.venv\Scripts\Activate.ps1
python devtools\live_errors.py --run "uvicorn app.main:app --port 8000 --reload" --root .
```

macOS (after activating `.venv`):

```bash
source .venv/bin/activate
python devtools/live_errors.py --run "uvicorn app.main:app --port 8000 --reload" --root .
```

The existing pipe mode still works. `python -m uvicorn` is recommended so server output is flushed.

```bash
# macOS/Linux
PYTHONUNBUFFERED=1 python -m uvicorn app.main:app --port 8000 2>&1 | python devtools/live_errors.py --pipe --root .
```

```bat
:: Windows cmd
set PYTHONUNBUFFERED=1
python -m uvicorn app.main:app --port 8000 2>&1 | python devtools\live_errors.py --pipe --root .
```

Options: `--run "<command>"` (the bridge starts the server), `--view {clean,all}` (`--all` is an alias; clean = errors/warnings only, all = includes normal requests), `--save {clean,raw,none}` (save mode on exit), `--no-menu` (skip menus). With no options, the bridge asks in a console; without a console it defaults to clean view and no save.

When saved, files go to `devtools/live_reports/<YYYYMMDD-HHMMSS>/`: `report.txt`, `summary.json`, and `clean.log` or `raw.log`. On the first save, `devtools/live_reports/.gitignore` is created automatically, and this repository's `.gitignore` also lists `devtools/live_reports/`. Without a console, nothing is saved.

JSON one-line logs are cleaned like text logs. Recognized keys: level (`level`/`levelname`/`severity`/`lvl`), message (`message`/`msg`/`event`), logger (`logger`/`name`), request id (`request_id`/`req_id`/`correlation_id`), `method`, path (`path`/`url`), status (`status`/`status_code`), client IP (`client_ip`/`client`/`ip`/`remote_addr`, falls back to `-`), and exception (`error`/`exc_info`/`exception`/`exc`/`traceback`/`stack`). Secret key values are masked as `[MASKED]`.

`--root` maps error file paths relative to the backend folder. `--studio` sets the studio address and defaults to `http://127.0.0.1:8765`. With the studio running, use `python devtools/live_errors.py --test-notify` to check the connection and map notification.

| Problem | Cause and fix |
|---|---|
| `[Errno 2] No such file or directory` / `can't open file` | Wrong working directory or missing file. Run from the project root with `python devtools/live_errors.py ...`, and do not run it from inside the devtools folder. |
| `python: command not found` (macOS) | `.venv` is not active. Run `source .venv/bin/activate` and try again. |
| Port already in use | Another program is using the same port. Check with `netstat -ano \| findstr :8000` (Windows) or `lsof -nP -iTCP:8000 -sTCP:LISTEN` (macOS/Linux), then stop it or pick another `--port`. |
| `Could not import module "app.main"` | Wrong working directory, or an installed `app` package is shadowing your project's `app` folder. Run from the project root; if not needed, `pip uninstall app` and add an empty `app/__init__.py`. |
| New API does not appear | The server is still running old code. Restart with `--reload`. |

### Run `logclean` on its own

```bash
python devtools/logclean.py --demo
python devtools/logclean.py error.log
uvicorn main:app 2>&1 | python devtools/logclean.py
python devtools/logclean.py --clip
python devtools/logclean.py error.log --json
```

### Folder structure

- `devtools/`: analyzer and command-line tools
- `docs/`: detailed documentation and images
- `samples/`: the `mini-library` and `vuln-demo` learning backends
- `tests/`: repository tests and test fixtures

```bash
source ~/.venvs/fsa/bin/activate
python -m unittest discover -s tests
(cd samples/vuln-demo && python -m pytest -q)
(cd samples/mini-library && python -m pytest -q)
```

## 11. Backlog and license

- **AWS lessons P40–P42** (S12): EC2/container deployment, security groups, IAM, and secret management are not covered yet.
- Compare analyzer results with an uploaded OpenAPI (`openapi.json`) file. The analyzed application will not be started to fetch its document.
- SSRF detection (P31), `bandit` and `pip-audit` integration (P37; the report currently gives manual-run instructions), unsafe `yaml.load`, trusting `X-Role`, `/debug/config`-like rules from the P38 practice app, and static checks for template `|safe` and frontend `innerHTML`.
- Taint analysis beyond one step, multi-table invariants, async races, and real PostgreSQL concurrency tests.
- YAML anchors, aliases, multiline flow collections, Helm/Kubernetes, and bracket-style `logclean` lines.
- Automatic `bandit` and `pip-audit` execution conflicts with the no-subprocess rule and needs separate design.

[MIT License](LICENSE)
