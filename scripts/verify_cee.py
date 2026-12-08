"""Drive the real app like a user and keep the evidence. Works on Windows and macOS.

Used by the verify-cee skill (.claude/skills/verify-cee/SKILL.md). Run with the project venv:

  python scripts/verify_cee.py doctor          # is everything ready to verify?
  python scripts/verify_cee.py run             # launch, drive every feature, clean up
  python scripts/verify_cee.py run ask-answer gap-path
  python scripts/verify_cee.py launch | drive <feature...> | cleanup
  python scripts/verify_cee.py shots           # README images into docs/assets, after launch (#270)
  python scripts/verify_cee.py run --source-db cee_84 --port 8684   # a private copy (#84)

It never touches your own database or app: it copies database `cee` (or --source-db) to
`cee_verify` (`<source-db>_verify`), starts its own Streamlit on port 8599 (or --port) with the
mock provider, and removes both at the end. Pass the same --source-db to drive and cleanup.
Evidence (screenshots, page text, steps.jsonl) stays in .verify-runs/<run-id>/.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import time
import urllib.request
from urllib.parse import quote
from datetime import datetime
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "src"))
RUNS = REPO / ".verify-runs"
STATE = RUNS / "instance.json"


def _env_value(name: str) -> str:
    # Same rule as scripts/_common.* and Compose: the environment wins over .env.
    if os.environ.get(name, "").strip():
        return os.environ[name].strip().strip('"')
    env_file = REPO / ".env"
    value = ""
    if env_file.is_file():
        for line in env_file.read_text(encoding="utf-8-sig").splitlines():
            m = re.match(rf"^\s*{name}\s*=\s*(.*)$", line)
            if m:
                value = m.group(1).strip().strip('"')
    return value


CONTAINER = _env_value("CEE_DB_CONTAINER") or "cee-db"   # resolved once, at import (#129)
SOURCE_DB, VERIFY_DB = "cee", "cee_verify"
PORT = 8599
WINDOWS = os.name == "nt"

ANSWERABLE_Q = "What does Edward Jones's 10-K say about its number of financial advisors?"
NO_EVIDENCE_Q = "What does LPL Financial's 10-K say about its number of financial advisors?"
TWO_FIRM_Q = "How do Morgan Stanley and Raymond James approach advisor recruiting?"  # #245: 2 sub-questions
# Q21: five firms + a theme (#117). The firms the coverage note must name are read from the
# database (theme_gap_expected): exactly those with no on-theme chunk the question may retrieve.
# A firm with one, even below the floor, takes its theme slot (#190) and is no gap (corpus-2026-11-16:
# RJF is the gap; with trade press loaded (#57) RJF has on-theme articles and no firm is).
THEME_GAP_Q = "What do we know about the generational wealth transfer, and how are these five preparing for it?"
THEME_GAP_NOTE = "No passages on the theme (Generational wealth transfer) for"
# ask-layout (#291): the answer above the evidence, footnotes into the cards, kept on a Coverage -> Ask round trip.
# (question id, list form expected): Q26 has its own time window, so its answer is a numbered list.
LAYOUT_QS = [("Q5", False), ("Q8", False), ("Q24", False), ("Q26", True)]
# ask-stop-retry (#277) runs last: it leaves query_log rows with no answer (the other features read the newest
# answered row anyway)
FEATURES = ["ask-answer", "ask-layout", "ask-progress", "open-citation", "gap-path", "invalid-chunk", "download-document", "coverage", "filters", "feedback",
            "search-mode", "architecture-page", "ask-demo", "ask-stop-retry"]
# ask-demo (#299, #301): the replay of the fixture's answers (?demo=1); the trap question and the decline question
DEMO_TRAP_Q, DEMO_DECLINE_Q = "Q4", "Q30"
DEMO_NO_MATCH_Q = "What is the weather in Paris tomorrow?"
DEMO_MAX_S = 5.0
ASSETS = REPO / "docs" / "assets"


# ---------- helpers ----------

def venv_python() -> Path:
    return REPO / (".venv/Scripts/python.exe" if WINDOWS else ".venv/bin/python")


def sh(args: list[str], check: bool = True, **kw) -> subprocess.CompletedProcess:
    r = subprocess.run(args, capture_output=True, text=True, **kw)
    if check and r.returncode != 0:
        raise RuntimeError(f"{' '.join(args[:4])}... failed: {(r.stderr or r.stdout).strip()[:400]}")
    return r


def psql(db: str, sql: str) -> str:
    return sh(["docker", "exec", CONTAINER, "psql", "-qtA", "-U", "cee", "-d", db, "-c", sql]).stdout.strip()


def db_url(db: str) -> str:
    from cee.config import settings
    base = settings().database_url
    return base.rsplit("/", 1)[0] + "/" + db


def theme_gap_expected(db: str) -> list[str]:
    """Q21's gap firms, derived from the database, not hard-coded: each firm the question names
    with no chunk that passes its entity filter, the theme's keyword filter and the question's
    document-type scope (the same SQL filters search() applies to the on-theme pool, #117)."""
    import psycopg
    from cee.answer.validate import _short_name
    from cee.retrieve.fts import doc_type_scope_sql, entity_filter, on_theme_filter, resolve
    q = resolve(THEME_GAP_Q)
    on_theme, on_params = on_theme_filter(q.themes)
    scope, scope_params = doc_type_scope_sql(q)
    gaps = []
    with psycopg.connect(db_url(db)) as conn:
        for e in q.entities:
            where, params = entity_filter([e])
            n = conn.execute(f"SELECT count(*) FROM chunks c JOIN documents d USING (doc_id) "
                             f"WHERE {where} AND {on_theme} AND {scope}",
                             params | on_params | scope_params).fetchone()[0]
            if n == 0:
                gaps.append(_short_name(e))
    return gaps


def health(port: int) -> bool:
    try:
        with urllib.request.urlopen(f"http://localhost:{port}/_stcore/health", timeout=2) as r:
            return r.status == 200
    except Exception:
        return False


def snapshot_name() -> str:
    # Every laptop has its own database; results are only comparable on the same snapshot.
    return psql(SOURCE_DB, "SELECT obj_description('public.documents'::regclass)") or "none (built locally)"


def git_head() -> str:
    r = sh(["git", "rev-parse", "HEAD"], check=False, cwd=REPO)
    return r.stdout.strip() or "unknown"


def load_state() -> dict | None:
    return json.loads(STATE.read_text(encoding="utf-8")) if STATE.exists() else None


def pid_alive(pid: int) -> bool:
    if WINDOWS:
        r = sh(["tasklist", "/FI", f"PID eq {pid}", "/NH"], check=False)
        return str(pid) in r.stdout
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False


# ---------- doctor ----------

def doctor(port: int = PORT) -> bool:
    checks: list[tuple[str, bool, str]] = []

    def check(name, fn):
        try:
            ok, detail = fn()
        except Exception as e:
            ok, detail = False, f"{type(e).__name__}: {e}"
        checks.append((name, ok, detail))
        print(f"[{'ok' if ok else 'FAIL'}] {name}: {detail}")

    check("python", lambda: (sys.version_info[:2] == (3, 11),
                             f"{sys.version.split()[0]} (need 3.11; run with {venv_python().relative_to(REPO)})"))
    check("docker", lambda: (shutil.which("docker") is not None
                             and sh(["docker", "info"], check=False).returncode == 0,
                             "running" if shutil.which("docker") else "not installed"))
    check("database", lambda: (psql(SOURCE_DB, "SELECT 1") == "1", f"container {CONTAINER}, db {SOURCE_DB}"))
    check("corpus", lambda: (lambda n: (n > 0, f"{n} chunks, snapshot {snapshot_name()} (restore one if 0)"))(
        int(psql(SOURCE_DB, "SELECT count(*) FROM chunks"))))

    def browser():
        from playwright.sync_api import sync_playwright
        with sync_playwright() as p:
            b = p.chromium.launch()
            b.close()
        return True, "playwright + chromium ready"
    check("browser", browser)

    def port_free():
        st = load_state()
        if health(port):
            mine = st and st.get("port") == port and pid_alive(st["pid"])
            return bool(mine), "our verify instance is up" if mine else f"port {port} used by another program"
        return True, f"port {port} free"
    check("port", port_free)

    bad = [c for c in checks if not c[1]]
    print("DOCTOR " + ("PASS" if not bad else f"FAIL ({', '.join(c[0] for c in bad)})"))
    return not bad


# ---------- launch / cleanup ----------

def launch(port: int = PORT) -> dict:
    st = load_state()
    if st and pid_alive(st["pid"]) and health(st["port"]):
        print(f"Reusing verify instance on port {st['port']} (run {st['run_id']})")
        return st
    if health(port):
        raise RuntimeError(f"Port {port} is used by a program this script did not start. Stop it or pass --port.")
    RUNS.mkdir(exist_ok=True)
    run_id = datetime.now().strftime("%Y%m%d-%H%M%S") + "-" + git_head()[:7]
    print(f"Copying database {SOURCE_DB} -> {VERIFY_DB}")
    psql("postgres", f"DROP DATABASE IF EXISTS {VERIFY_DB} WITH (FORCE);")
    psql("postgres", f"CREATE DATABASE {VERIFY_DB};")
    sh(["docker", "exec", CONTAINER, "sh", "-c",
        f"pg_dump -U cee -Fc {SOURCE_DB} | pg_restore -U cee -d {VERIFY_DB} --no-owner"])
    run_dir = RUNS / run_id
    run_dir.mkdir(parents=True)
    # MOCK_DELAY_S: the mock waits like a model would, so the progress trace can be seen mid-run (#80).
    # MAP=on (#247): the default, set explicitly so a teammate's older .env (MAP=off) cannot change the run.
    # MOCK_FAIL_FILE (#277): the ask-stop-retry driver writes "reduce" there to inject a failure, then removes it.
    env = {**os.environ, "DATABASE_URL": db_url(VERIFY_DB), "LLM_PROVIDER": "mock", "MOCK_DELAY_S": "1.5",
           "MAP": "on", "MOCK_FAIL_FILE": str(run_dir / MOCK_FAIL_NAME)}
    if os.environ.get("VERIFY_RETRIEVAL_MODE"):  # --mode: every feature runs in that search mode (#128)
        env["RETRIEVAL_MODE"] = os.environ["VERIFY_RETRIEVAL_MODE"]
    from cee.config import settings
    if not (env.get("RETRIEVAL_MODE") or settings().retrieval_mode).startswith("hybrid"):
        # the app opens on Smart search whenever vectors are on: an fts run turns them off, here and in the app
        env["CEE_VECTORS"] = os.environ["CEE_VECTORS"] = "off"
    log = open(run_dir / "app.log", "w", encoding="utf-8")
    flags = subprocess.CREATE_NEW_PROCESS_GROUP if WINDOWS else 0
    proc = subprocess.Popen(
        [sys.executable, "-m", "streamlit", "run", str(REPO / "src/cee/app/streamlit_app.py"),
         "--server.port", str(port), "--server.headless", "true",
         "--browser.gatherUsageStats", "false"],
        cwd=REPO, env=env, stdout=log, stderr=subprocess.STDOUT, creationflags=flags,
        start_new_session=not WINDOWS)
    st = {"pid": proc.pid, "port": port, "run_id": run_id, "head": git_head(), "snapshot": snapshot_name(),
          "started": datetime.now().isoformat(timespec="seconds")}
    STATE.write_text(json.dumps(st, indent=2), encoding="utf-8")
    for _ in range(60):
        if health(port):
            print(f"App ready at http://localhost:{port} (pid {proc.pid}, run {run_id})")
            return st
        if proc.poll() is not None:
            break
        time.sleep(1)
    cleanup()
    raise RuntimeError(f"App did not start; see {run_dir / 'app.log'}")


def cleanup() -> None:
    st = load_state()
    if st and pid_alive(st["pid"]):
        if WINDOWS:
            sh(["taskkill", "/PID", str(st["pid"]), "/T", "/F"], check=False)
        else:
            try:
                os.killpg(st["pid"], signal.SIGTERM)
            except OSError:
                pass
        print(f"Stopped app pid {st['pid']}")
    STATE.unlink(missing_ok=True)
    try:
        psql("postgres", f"DROP DATABASE IF EXISTS {VERIFY_DB} WITH (FORCE);")
        print(f"Dropped database {VERIFY_DB}")
    except RuntimeError as e:
        print(f"Could not drop {VERIFY_DB}: {e}")
    if st:
        print(f"Evidence kept in {RUNS / st['run_id']}")


# ---------- drive ----------

class Recorder:
    def __init__(self, run_dir: Path, feature: str, page):
        self.dir = run_dir / feature
        self.dir.mkdir(parents=True, exist_ok=True)
        self.feature, self.page, self.steps, self.n = feature, page, [], 0
        self.status = "PASS"

    def step(self, action: str, expected: str, ok: bool, actual: str) -> bool:
        self.n += 1
        shot = self.dir / f"{self.n:02d}.png"
        self.page.screenshot(path=str(shot), full_page=True)
        (self.dir / f"{self.n:02d}.page.txt").write_text(self.page.locator("body").inner_text(), encoding="utf-8")
        row = {"feature": self.feature, "step": self.n, "action": action, "expected": expected,
               "actual": actual, "result": "PASS" if ok else "FAIL", "screenshot": shot.name}
        self.steps.append(row)
        if not ok:
            self.status = "FAIL"
        print(f"  [{row['result']}] {action} -> {actual}")
        return ok

    def unreachable(self, why: str) -> None:
        if self.status != "FAIL":  # a step that could not run never hides one that failed
            self.status = "UNREACHABLE"
        self.steps.append({"feature": self.feature, "result": "UNREACHABLE", "actual": why})
        print(f"  [UNREACHABLE] {why}")


RENDER_TIMEOUT_S = 90


class RenderTimeout(RuntimeError):
    pass


def wait_idle(page) -> None:
    page.wait_for_load_state("networkidle")
    page.wait_for_function(
        "() => !document.querySelector('[data-testid=\"stStatusWidget\"]')", timeout=60000)
    page.wait_for_timeout(300)


def wait_for_text(page, texts: list[str], what: str) -> None:
    """Wait until the page shows a text only the finished render has (#83). wait_idle alone can
    return before Streamlit starts the rerun (websocket, no status widget yet): old page read."""
    try:
        page.wait_for_function("ts => document.body && ts.some(t => document.body.innerText.includes(t))",
                               arg=texts, timeout=RENDER_TIMEOUT_S * 1000)
    except Exception:  # playwright TimeoutError
        raise RenderTimeout(f"{what} did not render within {RENDER_TIMEOUT_S} s "
                            f"(waited for: {' / '.join(texts)})") from None
    wait_idle(page)


def fill_question(page, question: str) -> None:
    """The live Question box is a combo box (the bank questions, or typed text): type, press Enter to commit."""
    box = page.locator(".st-key-live_question input")
    box.wait_for(timeout=RENDER_TIMEOUT_S * 1000)
    box.click()
    page.keyboard.insert_text(question)   # like typing (Escape would clear the box)
    page.wait_for_timeout(300)
    page.keyboard.press("Enter")
    wait_idle(page)
    if page.locator("[role=option]").count():   # a list still open would cover the Ask button
        page.mouse.click(5, page.viewport_size["height"] // 2)
        page.wait_for_function("() => !document.querySelector('[role=option]')", timeout=RENDER_TIMEOUT_S * 1000)
    value = box.input_value()
    if value.strip() != question.strip():
        raise RenderTimeout(f"the Question box holds {value!r}, not the typed question")


def ask(page, base: str, question: str) -> None:
    page.goto(base)
    wait_idle(page)
    fill_question(page, question)
    page.get_by_role("button", name="Ask").click()
    # Every behavior (answer, boundary, gap, refuse) ends with the meta line "... | LLM called: ...".
    wait_for_text(page, ["LLM called:"], "the answer")


SOURCE_PAGE_DONE = ["Stored passage", "is not in the stored corpus"]


def citation_links(page):
    return page.locator("a[href*='?chunk=']")


def check_part_gaps(rec, page, what: str) -> None:
    """ask-part-gap (#215): every plan part with no claim of the mock's gets one code-built gap,
    flagged part_gap, shown on the page with its chip. Expected parts read from the newest
    query_log row (plan parts, the mock's claim part ids), not hard-coded: the mock's top 3
    passages decide which parts it cites."""
    import base64
    import json as _json
    # base64: passage text holds non-ASCII characters the console code page cannot decode
    b64 = psql(VERIFY_DB, "SELECT encode(convert_to(json_build_object('parts', filters->'plan'->'parts', "
                          "'aspects', filters->'plan'->'aspects', "
                          "'cells', filters->'map'->'cells', 'version', filters->'reduce'->>'version', "
                          "'answer', answer)::text, 'UTF8'), 'base64') FROM query_log WHERE answer IS NOT NULL ORDER BY query_id DESC LIMIT 1")
    row = _json.loads(base64.b64decode("".join(b64.split())).decode("utf-8"))
    parts = [p["id"] for p in row["parts"] or []]
    # #247: the reduce answers a part with a claim, an adjacent item or a matrix gap (code-built)
    cited = {c.get("part_id") for c in [*row["answer"]["claims"], *row["answer"]["adjacent"]]}
    if row.get("version") == "v8":   # #292 v8: a holding cell is covered by the evidence list under the answer
        cited |= {cid for cid, cell in (row.get("cells") or {}).items()
                  if cell.get("label") == "derived" or (cell.get("effective_label") == "fact")}
    if row.get("version") == "v9":   # #297 v9: only a holding cell the question did not ask for is in the evidence list
        aspects = {a.get("id"): a for a in row.get("aspects") or []}

        def holds(cell):
            return cell.get("effective_label") == "fact" or (
                cell.get("label") == "derived" and bool((cell.get("derivation") or {}).get("ok")))

        def asked(cell):   # mirrors cee.answer.validate.asked_cell
            a = aspects.get(cell.get("aspect_id")) or {}
            if not holds(cell) or a.get("kind") == "comparison" or a.get("proxy"):
                return False
            return cell.get("role") in ("named", "all", "research") or (
                cell.get("role") == "competitor" and cell.get("entity") in (a.get("asked_firms") or []))
        cited |= {cid for cid, cell in (row.get("cells") or {}).items() if holds(cell) and not asked(cell)}
    if row.get("version") in ("v7", "v9"):   # #292: a sentence with an aspect id covers each cell of it whose chunk it cites
        for cid, cell in (row.get("cells") or {}).items():
            own = {k for i in cell.get("items") or [] for k in i.get("chunk_ids") or []}
            if any(c.get("part_id") == cell.get("aspect_id") and own & set(c.get("chunk_ids") or [])
                   for c in row["answer"]["claims"]):
                cited.add(cid)
    gapped = {g.get("part_id") for g in row["answer"]["gaps"] if "part_gap" not in (g.get("flags") or [])}
    expected = [p for p in parts if p not in cited and p not in gapped]
    gaps = [g for g in row["answer"]["gaps"] if "part_gap" in (g.get("flags") or [])]
    body = page.locator("body").inner_text()
    shown = [g["what"] for g in gaps if g["what"] in body]
    ok = (sorted(g["part_id"] for g in gaps) == sorted(expected) and len(shown) == len(gaps)
          and body.count("part_gap") == len(gaps))
    rec.step(f"Read the part gaps of {what}",
             f"one 'part_gap' gap per plan part without a mock claim ({expected or 'none'}), each shown with its chip",
             ok, f"parts {parts}; mock claim parts {sorted(p for p in cited if p)}; part gaps "
                 f"{[(g['part_id'], g['what'][:70]) for g in gaps]}; shown {len(shown)}; chips {body.count('part_gap')}")


def question_text(qid: str) -> str:
    import yaml
    data = yaml.safe_load((REPO / "evals" / "questions.yaml").read_text(encoding="utf-8"))
    return next(q["text"] for q in data["questions"] if q["id"] == qid)


LAYOUT_JS = """() => {
  const top = el => el ? el.getBoundingClientRect().top : null;
  const ans = document.querySelector('.cee-answer');
  const head = document.querySelector('.cee-behavior h2');
  const cards = [...document.querySelectorAll('.cee-claim[id^="cee-ev-"]')];
  const hrefs = [...document.querySelectorAll('.cee-answer a[href^="#cee-ev-"]')].map(a => a.getAttribute('href'));
  return {answer: top(ans), heading: top(head), firstCard: top(cards[0]), cards: cards.length,
          list: !!document.querySelector('.cee-answer ol'), paragraph: !!document.querySelector('.cee-answer p'),
          footnotes: hrefs.length, missing: hrefs.filter(h => !document.getElementById(h.slice(1))),
          streamed: document.body.innerText.includes('Answer (in progress')};
}"""


def answer_layout(page) -> dict:
    return page.evaluate(LAYOUT_JS)


def check_layout(rec, page, what: str, want_list: bool) -> dict:
    """#291: the answer (or, with no claims, its heading) above the first evidence card; every footnote [n] has
    its card #cee-ev-n; a window / recency answer is a numbered list, any other a paragraph."""
    lay = answer_layout(page)
    above = lay["answer"] if lay["answer"] is not None else lay["heading"]
    form_ok = lay["answer"] is None or (lay["list"] if want_list else (lay["paragraph"] and not lay["list"]))
    ok = (above is not None and lay["cards"] > 0 and above < lay["firstCard"] and not lay["missing"]
          and (lay["footnotes"] > 0 or lay["answer"] is None) and form_ok and not lay["streamed"])
    rec.step(what, f"answer above the first evidence card, every footnote resolves, "
                   f"{'a numbered list' if want_list else 'a paragraph'}",
             ok, f"answer top={lay['answer']}, heading top={lay['heading']}, first card top={lay['firstCard']}, "
                 f"cards={lay['cards']}, footnotes={lay['footnotes']}, missing={lay['missing']}, "
                 f"list={lay['list']}, paragraph={lay['paragraph']}")
    return lay


def nav_to(page, name: str) -> None:
    """A click on the top navigation (same session: session state is kept), not page.goto (a new session)."""
    page.locator('[data-testid="stTopNavLink"]', has_text=name).first.click()


def check_footnote_click(rec, page) -> None:
    link = page.locator('.cee-answer a[href^="#cee-ev-"]').first
    if not link.count():
        return
    href = link.get_attribute("href")
    link.click()
    page.wait_for_timeout(300)
    target = page.evaluate("() => (document.querySelector(':target') || {}).id || null")
    rec.step("Click the first footnote (#291)", f"the page jumps to its evidence card ({href})",
             target == href[1:], f"location target={target}")


def check_reduce_version(rec, page, qid: str, want_list: bool) -> None:
    """#292: the reduce version the newest query_log row used: with REDUCE_PROMPT=v7 a list-form question keeps v5.2
    and any other gets v7, its paragraph opening with the mock's direct sentence ("In short: "); else the configured
    version (default REDUCE_PROMPT_DEFAULT: v8 from #292, v5.2 again since #297)."""
    from cee.config import REDUCE_PROMPT_DEFAULT
    configured = os.environ.get("REDUCE_PROMPT", "").strip() or REDUCE_PROMPT_DEFAULT
    synth = configured in ("v7", "v8", "v9")
    want = "v5.2" if (synth and want_list) else configured
    got = psql(VERIFY_DB, "SELECT coalesce(filters->'reduce'->>'version', 'none') FROM query_log ORDER BY query_id DESC LIMIT 1")
    first = page.evaluate("() => { const e = document.querySelector('.cee-answer p, .cee-answer li');"
                          " return e ? e.innerText.slice(0, 60) : ''; }")
    direct = (not (synth and not want_list)) or first.startswith("In short: ")
    rec.step(f"{qid}: read the reduce version of the newest query_log row (REDUCE_PROMPT={configured})",
             f"version {want}" + ("; the paragraph opens with the direct sentence" if want in ("v7", "v8", "v9") else ""),
             got == want and direct, f"version={got}; answer starts {first!r}")
    if want in ("v8", "v9"):
        check_computability_box(rec, page, qid, cap=want == "v8")


BOX_JS = """() => {
  const boxes = [...document.querySelectorAll('.cee-computability')];
  const hrefs = boxes.flatMap(b => [...b.querySelectorAll('a[href^="#cee-ev-"]')].map(a => a.getAttribute('href')));
  return {boxes: boxes.length, footnotes: hrefs.length, missing: hrefs.filter(h => !document.getElementById(h.slice(1))),
          sentences: document.querySelectorAll('.cee-answer .cee-sent').length,
          text: boxes.map(b => b.innerText.slice(0, 90))};
}"""


def check_computability_box(rec, page, qid: str, cap: bool = True) -> None:
    """#292 v8: at most 5 answer sentences (cap; #297 v9 has none); one Computability box per `answer.computations`
    entry of the newest query_log row (code-written COMPUTED / NOT_COMPUTED, inputs and population sources cited),
    each with footnotes that resolve to evidence cards."""
    n = int(psql(VERIFY_DB, "SELECT coalesce(jsonb_array_length((answer::jsonb)->'computations'), 0) FROM query_log "
                            "WHERE answer IS NOT NULL ORDER BY query_id DESC LIMIT 1") or 0)
    box = page.evaluate(BOX_JS)
    ok = (box["boxes"] == n and (not cap or box["sentences"] <= 5) and not box["missing"]
          and (n == 0 or box["footnotes"] >= n))
    rec.step(f"{qid}: read the Computability box ({'v8' if cap else 'v9'})",
             f"{n} box(es) as logged, each with resolving footnotes" + ("; at most 5 answer sentences" if cap else ""),
             ok, f"boxes={box['boxes']} logged={n} footnotes={box['footnotes']} missing={box['missing']} "
                 f"sentences={box['sentences']} text={box['text']}")


def feature_ask_layout(page, base, rec, ctx):
    """#291: answer above the evidence for Q5, Q8, Q24, Q26; footnotes resolve; a Coverage -> Ask round trip keeps
    the answer and the evidence (drawn from session state, no new run)."""
    for qid, want_list in LAYOUT_QS:
        ask(page, base, question_text(qid))
        lay = check_layout(rec, page, f"Ask {qid}; read the layout", want_list)
        check_reduce_version(rec, page, qid, want_list)
        if qid == "Q5":
            check_footnote_click(rec, page)
        before = int(psql(VERIFY_DB, "SELECT count(*) FROM query_log"))
        nav_to(page, "Coverage")
        wait_for_text(page, ["are not counted here"], "the Coverage page")
        nav_to(page, "Ask")
        wait_for_text(page, ["LLM called:"], "the Ask page after the round trip")
        again = check_layout(rec, page, f"{qid}: Coverage -> Ask round trip", want_list)
        after = int(psql(VERIFY_DB, "SELECT count(*) FROM query_log"))
        rec.step(f"{qid}: compare with the answer before the round trip",
                 "same evidence cards and footnotes, no new run (query_log unchanged)",
                 again["cards"] == lay["cards"] and again["footnotes"] == lay["footnotes"] and after == before,
                 f"cards {lay['cards']} -> {again['cards']}, footnotes {lay['footnotes']} -> {again['footnotes']}, "
                 f"query_log {before} -> {after}")


def feature_ask_answer(page, base, rec, ctx):
    page.goto(base)
    wait_idle(page)
    box = page.locator(".st-key-live_question input")
    box.wait_for(timeout=RENDER_TIMEOUT_S * 1000)
    box.click()
    page.wait_for_selector("[role=option]", timeout=RENDER_TIMEOUT_S * 1000)
    opts = page.get_by_role("option").all_inner_texts()   # a virtual list: only the visible rows are in the page
    page.mouse.click(5, page.viewport_size["height"] // 2)
    first = question_text("Q1")
    rec.step("Open the Question dropdown (live)", "bank questions listed, Q1 first (all 30: tests/test_demo_mode.py)",
             bool(opts) and opts[0] == first, f"{len(opts)} rows visible; first={opts[:1]}")
    before = int(psql(VERIFY_DB, "SELECT count(*) FROM query_log"))
    ask(page, base, ANSWERABLE_Q)
    body = page.locator("body").inner_text()
    heading = next((h for h in ("Answer (evidence only", "Answer", "Not in the corpus", "No evidence")
                    if page.get_by_role("heading", name=h).count()), None)
    rec.step("Ask the EDJ advisors question", "an answer heading", heading is not None, f"heading={heading!r}")
    n = citation_links(page).count()
    rec.step("Look at the claims", "at least one citation link", n > 0, f"{n} citation links")
    rec.step("Read the coverage note", "a visible line starting 'Coverage: searched'",
             "Coverage: searched" in body,
             next((l.strip() for l in body.splitlines() if l.strip().startswith("Coverage:")), "no coverage note"))
    rec.step("Read the footer", "mock provider, no LLM call", "LLM called: False" in body,
             "LLM called: False" if "LLM called: False" in body else "footer missing or LLM called")
    after = int(psql(VERIFY_DB, "SELECT count(*) FROM query_log"))
    rec.step("Check the query was logged (side effect)", "query_log +1", after == before + 1,
             f"query_log {before} -> {after}")
    # #247: the answer is written from the evidence matrix: the shown behavior is the matrix's (or the
    # documented re-judge by withhold_normative), nothing is cited outside the matrix, every cited id is
    # in the logged chunk ids (retrieval + corrective re-search, B1) and every citation chip is linked.
    row = psql(VERIFY_DB,
               "SELECT (filters->'map'->>'behavior') || '|' || (answer->>'behavior') || '|' || "
               "coalesce(filters->'reduce'->>'behavior_rejudged', 'none') || '|' || "
               "coalesce(filters->'reduce'->>'outside_matrix', 'none') || '|' || "
               "(SELECT count(*) FROM jsonb_array_elements(answer->'claims') c, "
               "jsonb_array_elements_text(c->'chunk_ids') id WHERE NOT (id = ANY(q.chunk_ids))) "
               "FROM query_log q WHERE q.answer IS NOT NULL ORDER BY query_id DESC LIMIT 1")
    parts = row.split("|")
    same = len(parts) == 5 and (parts[0] == parts[1] or (parts[1] == "answer_with_boundary" and parts[2] == "true"))
    unlinked = "not in the retrieved set" in page.locator("body").inner_text()
    rec.step("Read the newest query_log row: answer from the evidence matrix (#247)",
             "shown behavior = filters.map.behavior, 0 outside the matrix, 0 cited ids outside the logged "
             "chunk ids, no unlinked chip",
             same and parts[3] == "0" and parts[4] == "0" and not unlinked, f"{row}; unlinked chip={unlinked}")
    check_part_gaps(rec, page, "the EDJ advisors question (one sub-question)")
    ask(page, base, TWO_FIRM_Q)
    # exp/hybrid (#240, #249): every mode plans the two-firm question in two sub-questions; the expected gaps come
    # from the logged plan
    from cee.config import settings  # loads .env as the app does; the app inherits it
    hybrid = (os.environ.get("VERIFY_RETRIEVAL_MODE") or settings().retrieval_mode).startswith("hybrid")
    check_part_gaps(rec, page, "the two-firm question (two sub-questions" + (", hybrid" if hybrid else "") + ")")
    ask(page, base, THEME_GAP_Q)
    body = page.locator("body").inner_text()
    line = next((l.strip() for l in body.splitlines() if l.strip().startswith("Coverage:")), "no coverage note")
    expected = theme_gap_expected(VERIFY_DB)
    named = (line.split(THEME_GAP_NOTE, 1)[1].split(".")[0].strip().split(", ")
             if THEME_GAP_NOTE in line else [])  # no short name holds a period
    want = (f"coverage note says '{THEME_GAP_NOTE} {', '.join(expected)}.'" if expected
            else f"no '{THEME_GAP_NOTE}' in the coverage note")
    rec.step("Ask the five firms about the wealth transfer (Q21)",
             f"{want} (gap firms read from the database: no on-theme chunk)",
             line != "no coverage note" and sorted(named) == sorted(expected),
             f"expected gaps {expected}; note: {line}")


def open_trace(page) -> list[str]:
    """Click the collapsed trace open; return its lines."""
    page.get_by_text("How this answer was built", exact=False).first.click()
    page.locator(".cee-trace").first.wait_for(state="visible", timeout=10000)
    # Without the ✓/… marks: they are a visual cue only, and a GBK console cannot print them.
    lines = page.locator(".cee-trace").first.inner_text().splitlines()
    return [l.strip().lstrip("…✓–✗·").strip() for l in lines if l.strip()]


def feature_ask_progress(page, base, rec, ctx):
    page.goto(base)
    wait_idle(page)
    fill_question(page, ANSWERABLE_Q)
    page.get_by_role("button", name="Ask").click()
    # #272 progressive page: the plan first (the mock map waits MOCK_DELAY_S, so the evidence is not there
    # yet), then the map call's cited evidence (the mock reduce waits too, so the answer is not there yet).
    page.wait_for_function("() => document.body.innerText.includes('Plan:')", timeout=RENDER_TIMEOUT_S * 1000)
    body = page.locator("body").inner_text()
    rec.step("Ask; look as soon as the plan shows (#272)", "the plan line, no evidence and no answer yet",
             "Plan: Decomposing the question" in body and "Evidence so far" not in body and "LLM called:" not in body,
             next((l for l in body.splitlines() if l.startswith("Plan:")), "")[:200])
    page.wait_for_function("() => document.body.innerText.includes('Evidence so far')",
                           timeout=RENDER_TIMEOUT_S * 1000)
    body = page.locator("body").inner_text()
    cards = page.locator(".cee-claim", has_text="EVIDENCE - Edward Jones")
    chips = cards.first.locator(".cee-chip").count() if cards.count() else 0
    rec.step("Look again while the answer is still being written (#272)",
             "'Evidence so far' with at least one Edward Jones evidence card carrying a citation chip; no answer yet",
             cards.count() > 0 and chips > 0 and "LLM called:" not in body,
             f"evidence cards={cards.count()}, chips on the first={chips}, answer shown={'LLM called:' in body}")
    # The verify app's mock waits MOCK_DELAY_S in the mock map and the mock reduce (#248: the question
    # takes map.a1.EDJ -> behavior answer -> the reduce call): the page is caught mid-run.
    page.wait_for_function("() => document.body.innerText.includes('Synthesizing the answer')",
                           timeout=RENDER_TIMEOUT_S * 1000)
    body = page.locator("body").inner_text()
    bar = page.locator('[data-testid="stProgress"]').count() > 0
    early = bar and "Reading the question:" in body and "LLM called:" not in body
    rec.step("Ask; look while the answer is being built", "progress bar and step lines, no answer yet",
             early, f"progress bar={bar}, first step shown={'Reading the question:' in body}, "
                    f"answer shown={'LLM called:' in body}")
    # #275 streamed answer: the mock reduce feeds its output through the stream parser and waits MOCK_DELAY_S
    # after the claim, so the checked claim is on the page before the final answer.
    page.wait_for_function("() => document.body.innerText.includes('Answer (in progress')",
                           timeout=RENDER_TIMEOUT_S * 1000)
    body = page.locator("body").inner_text()
    lay = answer_layout(page)
    sentences = page.locator(".cee-answer .cee-sent").count()
    rec.step("Look while the answer streams (#275, #291)",
             "'Answer (in progress: checks running)' above the first evidence card: checked sentences with "
             "footnotes into the cards, every footnote resolves; no final answer yet",
             sentences > 0 and lay["footnotes"] > 0 and not lay["missing"] and lay["answer"] is not None
             and lay["firstCard"] is not None and lay["answer"] < lay["firstCard"] and "LLM called:" not in body,
             f"streamed sentences={sentences}, footnotes={lay['footnotes']}, missing={lay['missing']}, "
             f"answer top={lay['answer']}, first card top={lay['firstCard']}, answer shown={'LLM called:' in body}")
    wait_for_text(page, ["LLM called:"], "the answer")
    body = page.locator("body").inner_text()
    rec.step("Look once the answer is ready (#275)", "the in-progress block is gone; the final answer shows",
             "Answer (in progress" not in body and "CLAIM (CHECKING)" not in body and "LLM called:" in body,
             f"in-progress shown={'Answer (in progress' in body}, answer shown={'LLM called:' in body}")
    status = page.get_by_text("How this answer was built", exact=False)
    hidden = not page.locator(".cee-trace").first.is_visible()
    rec.step("Look above the answer", "a collapsed 'How this answer was built' box",
             status.count() > 0 and hidden, f"box={status.count() > 0}, trace hidden={hidden}")
    lines = open_trace(page)
    from cee.ask import STAGES   # #248: 9 stages; the count is never a literal
    rec.step("Open the trace", f"{len(STAGES)} step lines", len(lines) == len(STAGES), " / ".join(lines)[:400])
    map_line = next((l for l in lines if l.startswith("Map step") or l.startswith("Extracting from")), "")
    rec.step("Read the extract line (#246, #248)",
             "'Extracting from 1 firm (no model call): N cells: ...; behavior by code: answer'",
             map_line.startswith("Extracting from 1 firm (no model call):")
             and map_line.endswith("behavior by code: answer"), map_line)
    research = next((l for l in lines if l.startswith("Re-search")), "")
    rec.step("Read the re-search line (#248)", "'Re-search...' (nothing to re-search, or what was re-searched)",
             research.startswith(("Re-search: every sub-question has evidence", "Re-searching sub-questions")),
             research)
    plan = next((l for l in lines if l.startswith("Decomposing the question")), "")
    rec.step("Read the decompose line (#214, #245, #248)",
             "'Decomposing the question (rules, no model call): 1 aspect x 1 firm = 1 sub-question: a1.EDJ'",
             "(rules, no model call): 1 aspect x 1 firm = 1 sub-question: a1.EDJ" in plan, plan)
    body = page.locator("body").inner_text()
    n_meta = re.search(r"(\d+) passages found", body)
    n_trace = re.search(r"Searching 1 sub-question: (\d+) passage", " ".join(lines))
    same = bool(n_meta and n_trace and n_meta.group(1) == n_trace.group(1))
    rec.step("Compare the search line with the footer", "same passage count", same,
             f"trace {n_trace.group(1) if n_trace else '?'} vs footer {n_meta.group(1) if n_meta else '?'}")
    # #248: the synthesize line is the reduce's (the extract line also says "no model call")
    model = next((l for l in lines if l.startswith("Synthesizing the answer")), "")
    check = next((l for l in lines if "Checking citations" in l), "")
    rec.step("Read the synthesize and citation lines",
             "'Synthesizing the answer from the evidence matrix (one call)' and 'N matched'",
             "from the evidence matrix (one call)" in model and "matched" in check, f"{model} | {check}")
    named = page_provider_words(page)   # #303: trace (open), plan line, status, footer; corpus text left out
    names_in_trace = provider_words(" | ".join(lines))
    rec.step("Read the whole page and every trace line (#303)",
             "no provider or model name (deepseek, anthropic, openai, claude, mock, a model id) and no 'model:' field",
             not named and not names_in_trace and "LLM called:" in page.locator("body").inner_text(),
             f"page names={named}; trace names={names_in_trace}")
    ask(page, base, NO_EVIDENCE_Q)
    lines = open_trace(page)
    model = next((l for l in lines if l.startswith("No passages found: no model call")), "")
    body = page.locator("body").inner_text()
    rec.step("Ask the no-evidence question, open the trace", "model step skipped, no model call",
             "no model call" in model and "LLM called: False" in body, model)
    # plan-parts (#214, #245): a two-firm question is one sub-question per firm, and the plan is logged
    # exp/hybrid (#249): the hybrid modes search the sub-questions through main's loop with hybrid.search;
    # the page shows the plain label (ask_page.mode_label, #128) at the end of the search line
    from cee.config import settings  # loads .env as the app does; the app inherits it
    hybrid = (os.environ.get("VERIFY_RETRIEVAL_MODE") or settings().retrieval_mode).startswith("hybrid")
    ask(page, base, TWO_FIRM_Q)
    lines = open_trace(page)
    plan = next((l for l in lines if l.startswith("Decomposing the question")), "")
    search_line = next((l for l in lines if l.startswith("Searching ")), "")
    extract_line = next((l for l in lines if l.startswith("Extracting from")), "")
    rec.step("Ask a two-firm question, open the trace",
             "decompose '1 aspect x 2 firms = 2 sub-questions: a1.MS; a1.RJF', 'Searching 2 sub-questions: ...', "
             "'Extracting from 2 firms ...'" + (", search line ending '(Smart search)'" if hybrid else ""),
             "1 aspect x 2 firms = 2 sub-questions: a1.MS; a1.RJF" in plan
             and search_line.startswith("Searching 2 sub-questions: ") and extract_line.startswith("Extracting from 2 firms")
             and search_line.endswith("(Smart search)") == hybrid,
             f"{plan} | {search_line} | {extract_line}")
    row = psql(VERIFY_DB, "SELECT (filters->'plan'->>'source') || '|' || jsonb_array_length(filters->'plan'->'parts')"
                          " || '|' || (filters->'llm_calls')::text || '|' || (filters->'cost'->>'calls') || '|' || "
                          "(filters->'cost'->>'usd') FROM query_log WHERE answer IS NOT NULL ORDER BY query_id DESC LIMIT 1")
    rec.step("Read the newest query_log row (side effect)",
             "plan source rules, 2 sub-questions, llm_calls all 0 and cost 0 calls / $0 (#248; the mock map and "
             "reduce are not paid calls)",
             row.replace(" ", "") in ('rules|2|{"map":0,"remap":0,"answer":0,"planner":0}|0|0',
                                      'rules|2|{"map":0,"remap":0,"answer":0,"planner":0}|0|0.0'), row)


PDF_PAGE_SAMPLES = ["MS-SUPP-2026Q3#16", "SCHW-DECK-2026Q2#53"]  # a table page and a deck page (#53 comment)


def check_context(rec, page, chunk_id: str) -> None:
    """cite-context: the cited chunk is marked and its same-section neighbours are shown."""
    row = psql(VERIFY_DB, "SELECT doc_id || '|' || seq || '|' || coalesce(section, '') FROM chunks "
                          f"WHERE chunk_id = '{chunk_id}'")
    doc_id, seq, section = row.split("|", 2)
    quoted = "'" + section.replace("'", "''") + "'" if section else "NULL"
    want = int(psql(VERIFY_DB, f"SELECT count(*) FROM chunks WHERE doc_id = '{doc_id}' AND seq <> {seq} "
                               f"AND seq BETWEEN {int(seq) - 2} AND {int(seq) + 2} "
                               f"AND section IS NOT DISTINCT FROM {quoted}"))
    body = page.locator("body").inner_text()
    cited = body.count("CITED PASSAGE")
    neighbours = body.count("NEIGHBOURING PASSAGE")
    rec.step("Check the passage is shown in context (cite-context)",
             f"one CITED PASSAGE tag for {chunk_id} and {want} neighbouring passages from the same section",
             cited == 1 and f"CITED PASSAGE · {chunk_id}" in body and neighbours == want,
             f"{cited} cited, {neighbours} neighbouring (database: {want})")


def words(text: str) -> set[str]:
    return {w for w in re.findall(r"[a-z0-9]+", text.lower()) if len(w) > 3}


def check_pdf_pages(rec, page) -> None:
    """cite-page: for PDF chunks the page shown is chunks.page, and that page holds the chunk's text."""
    import pymupdf
    from cee.config import FileNotAvailable, resolve_path
    ids = list(PDF_PAGE_SAMPLES)
    others = psql(VERIFY_DB, "SELECT c.chunk_id FROM chunks c JOIN documents d USING (doc_id) "
                             "WHERE c.page IS NOT NULL AND d.doc_type IN ('deck', 'supplement') "
                             "AND length(c.text) > 300 ORDER BY md5(c.chunk_id) LIMIT 6")
    ids += [i for i in others.split() if i not in ids][: 5 - len(ids)]
    checked = 0
    for cid in ids:
        row = psql(VERIFY_DB, "SELECT c.page || '|' || d.storage_path FROM chunks c JOIN documents d USING (doc_id) "
                              f"WHERE c.chunk_id = '{cid}'")
        if not row:
            continue
        n, storage = row.split("|", 1)
        try:
            path = resolve_path(storage)
        except FileNotAvailable:
            rec.unreachable(f"raw PDF for {cid} not available (precondition: CORPUS_SHARE_PATH or data/raw/)")
            return
        with pymupdf.open(path) as doc:
            total = doc.page_count
            on_page = words(doc[int(n) - 1].get_text("text"))
        page.goto(page.url.split("?")[0] + "?chunk=" + quote(cid))
        # Texts only this chunk's page has: the previous source page also shows "Download stored
        # document", so waiting for that could read the old page before the PDF page renders.
        wait_for_text(page, [f"Page {n} of {total} of the stored PDF", f"Page {n} is not in the stored PDF",
                             "Could not open the PDF page", "is not in the stored corpus"],
                      f"the source page for {cid}")
        image = page.locator('[data-testid="stImage"] img')
        try:
            image.first.wait_for(timeout=RENDER_TIMEOUT_S * 1000)
        except Exception:  # no image: the step below reports it
            pass
        body = page.locator("body").inner_text()
        chunk_words = words(psql(VERIFY_DB, f"SELECT text FROM chunks WHERE chunk_id = '{cid}'"))
        share = len(chunk_words & on_page) / max(len(chunk_words), 1)
        shown = page.locator('[data-testid="stImage"] img').count()
        ok = f"Page {n} of {total} of the stored PDF" in body and shown == 1 and share >= 0.8
        rec.step(f"Check the PDF page for {cid} (cite-page)",
                 f"page {n} of {total} is shown as an image, and the chunk's words are on that PDF page",
                 ok, f"caption {'ok' if f'Page {n} of {total}' in body else 'missing'}, {shown} page image, "
                     f"{share:.0%} of the chunk's words on page {n}")
        checked += 1
    if not checked:
        rec.unreachable("no PDF chunks with a page number in the corpus")


def check_date_label(rec, page, source_chunk: str) -> None:
    """cite-date: an undated page (date_basis = retrieved, ADR-007 T-09) says "Page content as of",
    never "Filed:"; a source-dated chunk still says "Filed:"."""
    row = psql(VERIFY_DB, "SELECT c.chunk_id || '|' || d.published_at FROM chunks c JOIN documents d USING (doc_id) "
                          "WHERE d.date_basis = 'retrieved' ORDER BY c.chunk_id LIMIT 1")
    if not row:
        rec.unreachable("no date_basis = 'retrieved' document in the database (cite-date)")
        return
    cid, published = row.split("|", 1)
    page.goto(page.url.split("?")[0] + "?chunk=" + quote(cid))
    wait_for_text(page, [f"Chunk: {cid}", "is not in the stored corpus"], f"the source page for {cid}")
    body = page.locator("body").inner_text()
    want = f"Page content as of: {published}"
    rec.step(f"Open undated page chunk {cid} (cite-date)", f"'{want}' and no 'Filed:'",
             want in body and "Filed:" not in body,
             f"'{want}' {'shown' if want in body else 'missing'}, 'Filed:' {'shown' if 'Filed:' in body else 'absent'}")
    page.goto(page.url.split("?")[0] + "?chunk=" + quote(source_chunk))
    wait_for_text(page, [f"Chunk: {source_chunk}", "is not in the stored corpus"], f"the source page for {source_chunk}")
    body = page.locator("body").inner_text()
    rec.step(f"Reopen source-dated chunk {source_chunk} (cite-date)", "'Filed:' and no 'Page content as of'",
             "Filed:" in body and "Page content as of" not in body,
             f"'Filed:' {'shown' if 'Filed:' in body else 'missing'}")


def wait_for_cited(page, chunk_id: str) -> None:
    """#248 (flake in run 20261119-230844): the source page header ('Stored passage') can render before
    the cited passage; wait for its 'CITED PASSAGE · <id>' tag (or the 'not in the stored corpus' error)
    with the render timeout, so the body is never read half-drawn. A page that never draws it is a
    RenderTimeout, not a wrong FAIL."""
    wait_for_text(page, [f"CITED PASSAGE · {chunk_id}", "is not in the stored corpus"],
                  f"the cited passage {chunk_id}")


def feature_open_citation(page, base, rec, ctx):
    ask(page, base, ANSWERABLE_Q)
    link = citation_links(page).first
    if not link.count():
        rec.step("Find a citation", "a citation link", False, "no citation links")
        return
    # Count every chip, linked or not: an unmatched citation is shown unlinked but still labelled.
    n = page.locator(".cee-chip").count()
    labelled = page.locator(".cee-cite .cee-chip").count()
    tiered = page.locator(".cee-cite .cee-tier").count()
    rec.step("Check each citation shows source and tier", "every citation chip has a source label and a tier badge",
             n > 0 and labelled == n == tiered, f"{n} citations, {labelled} with a source label, {tiered} with a tier")
    chunk_id = link.inner_text().strip()
    # Streamlit opens markdown links in a new tab, as a user would see it.
    with page.context.expect_page() as new_tab:
        link.click()
    source = new_tab.value
    wait_for_text(source, SOURCE_PAGE_DONE, "the source page")
    wait_for_cited(source, chunk_id)   # #248: the passage itself renders after the page header
    rec.page = source
    body = source.locator("body").inner_text()
    rec.step(f"Click citation {chunk_id}", "a new tab with the source page for that chunk",
             f"Chunk: {chunk_id}" in body and "Stored passage" in body,
             "source page opened" if "Stored passage" in body else body.strip()[:120])
    stored = psql(VERIFY_DB, f"SELECT left(text, 200) FROM chunks WHERE chunk_id = '{chunk_id}'")
    snippet = " ".join(stored.split())[:80]
    match = bool(snippet) and snippet in " ".join(body.split())
    rec.step("Compare the source page passage with the database (read-back)", "the stored text",
             match, f"first 80 chars {'match' if match else 'differ'}")
    check_context(rec, source, chunk_id)
    check_pdf_pages(rec, source)
    check_date_label(rec, source, chunk_id)
    source.close()
    rec.page = page
    ctx["chunk_id"] = chunk_id


def feature_gap_path(page, base, rec, ctx):
    ask(page, base, NO_EVIDENCE_Q)
    body = page.locator("body").inner_text()
    gap = any(page.get_by_role("heading", name=h).count() for h in ("Not in the corpus", "No evidence"))
    rec.step("Ask about a firm with no stored filings", "'Not in the corpus' or 'No evidence'", gap,
             next((h for h in ("Not in the corpus", "No evidence", "Answer") if h in body), "no heading"))
    rec.step("Look for invented citations", "no citation links", citation_links(page).count() == 0,
             f"{citation_links(page).count()} citation links")
    rec.step("Look for the gap note", "a 'Gap:' box", "Gap:" in body, "present" if "Gap:" in body else "missing")
    plain = "That is a valid result, not an error" in body or "do not answer this directly" in body
    rec.step("Read the line under the heading (#119)", "a plain sentence saying no evidence is a valid result",
             plain, "present" if plain else "missing")
    footer = re.search(r"firms: ([^|]*)\|", body)
    firms = footer.group(1).strip() if footer else "no footer"
    rec.step("Read the footer's firms", "the gap firm, e.g. 'LPLA (no documents)', not 'none' (#50)",
             firms not in ("none", "no footer"), firms)


def feature_invalid_chunk(page, base, rec, ctx):
    page.goto(base + "?chunk=NOT-A-REAL-CHUNK")
    wait_for_text(page, SOURCE_PAGE_DONE, "the source page")
    body = page.locator("body").inner_text()
    rec.step("Open a chunk ID that does not exist", "a clear 'not in the stored corpus' error",
             "is not in the stored corpus" in body, "error shown" if "is not in the stored corpus" in body else "no error")


def feature_download_document(page, base, rec, ctx):
    chunk_id = ctx.get("chunk_id") or psql(VERIFY_DB, "SELECT chunk_id FROM chunks LIMIT 1")
    page.goto(base + "?chunk=" + quote(chunk_id))
    wait_for_text(page, ["Download stored document", "not found locally", "is not in the stored corpus"],
                  "the source page")
    button = page.get_by_role("button", name="Download stored document")
    if not button.count():
        body = page.locator("body").inner_text()
        note = next((l for l in body.splitlines() if "not found locally" in l), "no download button")
        rec.step("Open the source page", "a download button or a clear 'not found locally' note",
                 "not found locally" in body, note[:160])
        rec.unreachable("raw file not in data/raw/ (precondition: copy it from the team Box link)")
        return
    with page.expect_download() as d:
        button.click()
    path = rec.dir / d.value.suggested_filename
    d.value.save_as(path)
    got = hashlib.sha256(path.read_bytes()).hexdigest()
    want = psql(VERIFY_DB, f"SELECT d.sha256 FROM chunks c JOIN documents d USING (doc_id) WHERE c.chunk_id = '{chunk_id}'")
    rec.step("Download the stored document", "sha256 matches the documents table", got == want,
             f"sha256 {'match' if got == want else 'differs'} ({got[:12]})")


def feature_coverage(page, base, rec, ctx):
    page.goto(base + "coverage")
    wait_for_text(page, ["are not counted here"], "the Coverage page")
    body = " ".join(page.locator("body").inner_text().split())
    rec.step("Open the Coverage page", "a table with firms and document types",
             "EDJ" in body and "10-K" in body,
             "table shown" if "EDJ" in body else "no table")
    n, first, last = psql(VERIFY_DB, "SELECT count(*), min(published_at) FILTER (WHERE date_basis = 'source'), "
                                     "max(published_at) FILTER (WHERE date_basis = 'source') FROM documents "
                                     "WHERE entity_id = 'EDJ' AND doc_type = '10-K'").split("|")
    n = int(n)
    from cee.app.views.coverage_page import cell_state
    cadence = psql(VERIFY_DB, "SELECT expected_cadence FROM source_registry "
                              "WHERE entity_id = 'EDJ' AND doc_type = '10-K' LIMIT 1") or None
    state = cell_state(n, cadence).upper()
    span = first if first == last else f"{first} to {last}"
    want = f"{state} " + ("0 docs" if n == 0 else f"{n} doc{'' if n == 1 else 's'} {span}")
    rec.step("Read back EDJ 10-K from the database", f"cell '{want}'", want in body,
             "cell matches" if want in body else "cell differs from the database")
    empty = psql(VERIFY_DB, "SELECT count(*) FROM source_registry r WHERE r.entity_id = 'EDJ' AND NOT EXISTS "
                            "(SELECT 1 FROM documents d WHERE d.entity_id = r.entity_id AND d.doc_type = r.doc_type)")
    rec.step("Empty combinations are marked", "an EMPTY cell for each registry type with no document",
             int(empty) == 0 or "EMPTY 0 docs" in body, f"{empty} EDJ types empty in the database")
    rec.step("Research note", "says research reports are not counted; no internal issue number",
             "Research reports (tier 5) are not counted here" in body and "#81" not in body,
             "note present" if "are not counted here" in body else "note missing")
    nobody = psql(VERIFY_DB, "SELECT string_agg(DISTINCT r.doc_type, ',' ORDER BY r.doc_type) FROM source_registry r "
                             "WHERE NOT EXISTS (SELECT 1 FROM documents d WHERE d.doc_type = r.doc_type "
                             "AND d.entity_id IS NOT NULL)")
    gone = [t for t in (nobody or "").split(",") if t]
    heads = page.locator("table.cee-grid thead th").all_inner_texts()
    ok = all(t not in [h.strip() for h in heads] for t in gone) and (not gone or "Not shown: " in body)
    rec.step("Types with nothing stored for any firm", "no column for them; the note names them", ok,
             f"types with no document: {gone}; columns: {[h.strip() for h in heads if h.strip()]}")


FILTER_Q = "What do the firms say about advisor recruiting?"
FILTER_FIRM, FILTER_FROM, FILTER_TO, FILTER_KEYWORD = "RJF", "2026-01-01", "2026-06-30", "advisor"


def feature_filters(page, base, rec, ctx):
    page.goto(base)
    wait_idle(page)
    side = page.locator("[data-testid='stSidebar']")
    side.get_by_text("Filters", exact=True).wait_for(timeout=RENDER_TIMEOUT_S * 1000)
    # search-mode: main draws the Exact match / Smart search switch locked, with a pointer to exp/hybrid
    side.locator("[data-testid='stRadioOption']").nth(1).wait_for(state="attached", timeout=RENDER_TIMEOUT_S * 1000)
    text = " ".join(side.inner_text().split())
    radios = side.locator("[data-testid='stRadio'] input")
    locked = radios.count() == 2 and all(radios.nth(i).is_disabled() for i in range(2))
    branch_hint = "On the exp/hybrid branch" in page.content()   # the Smart search "?" tooltip (CSS)
    marks = page.evaluate("""() => [...document.querySelectorAll(
        '.st-key-search_mode [data-testid="stRadioOption"] [data-testid="stMarkdownContainer"] p')]
        .map(o => getComputedStyle(o, '::after').content)""")
    ok = ("Search mode" in text and "Smart search" in text and marks == ['"?"', '"?"'] and (locked or not branch_hint)
          and "Switch to that branch" not in text)
    rec.step("Look at the sidebar's Search mode", "switch shown, a ? on each option, no long note; locked on main", ok,
             f"locked={locked}, branch tip={branch_hint}, marks={marks}")
    tips = []
    for opt in side.locator("[data-testid='stRadioOption']").all():
        opt.hover(force=True)   # main: the options are disabled, a real mouse still shows the tip
        tips.append(opt.evaluate("o => getComputedStyle(o, '::before').content"))
    page.mouse.move(700, 450)
    ok = len(tips) == 2 and len(set(tips)) == 2 and all(len(t) > 10 for t in tips) and "meaning" in tips[1]
    rec.step("Hover each option's ?", "two different one-sentence tips; Smart search names what it adds", ok,
             f"tips={tips}")
    side.locator("[data-testid='stMultiSelect'] input").click()
    page.get_by_role("option", name=re.compile(rf"^{FILTER_FIRM} ")).click()
    page.keyboard.press("Escape")
    dates = side.locator("[data-testid='stDateInput'] input")  # this Streamlit: a start and an end date box
    dates.nth(0).fill(FILTER_FROM)
    dates.nth(1).fill(FILTER_TO)
    dates.nth(1).press("Enter")
    side.get_by_role("textbox", name="Keywords").fill(FILTER_KEYWORD)
    side.get_by_role("textbox", name="Keywords").press("Enter")
    wait_idle(page)
    fill_question(page, FILTER_Q)
    page.get_by_role("button", name="Ask").click()
    wait_for_text(page, ["LLM called:"], "the filtered answer")
    body = " ".join(page.locator("body").inner_text().split())
    want = f"filters: firms {FILTER_FIRM}; dates {FILTER_FROM} to {FILTER_TO}; keywords {FILTER_KEYWORD}"
    rec.step("Set firm, date range and keyword, then ask", f"meta line '{want}'", want in body,
             "meta line matches" if want in body else "filters missing from the meta line")
    ids = [l.inner_text().strip() for l in citation_links(page).all()]
    rec.step("Look at the claims", "at least one citation link", bool(ids), f"{len(ids)} citation links")
    rows = psql(VERIFY_DB, "SELECT c.chunk_id, d.entity_id, d.published_at, d.date_basis, "
                           f"(c.tsv @@ phraseto_tsquery('english', '{FILTER_KEYWORD}')) FROM chunks c "
                           "JOIN documents d USING (doc_id) WHERE c.chunk_id = ANY(ARRAY["
                           + ",".join("'" + i.replace("'", "''") + "'" for i in ids) + "]::text[])").splitlines() if ids else []
    rows = [r.split("|") for r in rows]
    other = [r[0] for r in rows if r[1] != FILTER_FIRM]
    rec.step("Read back the cited chunks: firm", f"every cited chunk is {FILTER_FIRM}", not other and bool(rows),
             f"{len(rows)} cited chunks, {len(other)} from another firm {other[:3]}")
    outside = [r[0] for r in rows if not (FILTER_FROM <= r[2] <= FILTER_TO and r[3] == "source")]
    rec.step("Read back the cited chunks: dates", f"published {FILTER_FROM} to {FILTER_TO}", not outside and bool(rows),
             f"{len(outside)} outside the range {outside[:3]}")
    nokw = [r[0] for r in rows if r[4] != "t"]
    rec.step("Read back the cited chunks: keyword", f"every cited chunk contains '{FILTER_KEYWORD}'",
             not nokw and bool(rows), f"{len(nokw)} without the keyword {nokw[:3]}")
    logged = psql(VERIFY_DB, "SELECT filters->>'firm_filter', filters->>'date_range', filters->>'keywords' "
                             "FROM query_log WHERE answer IS NOT NULL ORDER BY query_id DESC LIMIT 1")
    rec.step("Check the query log (side effect)", "filters stored with the query",
             FILTER_FIRM in logged and FILTER_FROM in logged and FILTER_KEYWORD in logged, logged)
    prompt = (REPO / "src/cee/answer/prompt.py").read_text(encoding="utf-8")
    rec.step("Filters stay out of the prompt", "prompt.py never reads the filter fields",
             not any(f in prompt for f in ("firm_filter", "date_range", "keywords")), "prompt.py checked")


def send_feedback(page, rating: str, comment: str) -> None:
    form = page.locator("[data-testid='stForm']")
    form.get_by_text(rating, exact=True).click()
    form.get_by_role("textbox", name="Comment (optional)").fill(comment)
    form.get_by_role("button", name="Send feedback").click()
    wait_for_text(page, ["Feedback saved for query", "Feedback updated for query"], "the feedback message")


def feature_feedback(page, base, rec, ctx):
    ask(page, base, ANSWERABLE_Q)
    m = re.search(r"Query #(\d+)", page.locator("body").inner_text())
    rec.step("Ask the EDJ advisors question", "a query number in the meta line", bool(m),
             f"query #{m.group(1)}" if m else "no query number")
    if not m:
        return
    qid = m.group(1)
    rows = lambda: psql(VERIFY_DB, f"SELECT rating, coalesce(comment, '') FROM query_feedback WHERE query_id = {qid}").splitlines()
    send_feedback(page, "Not helpful", "verify-cee: wrong period")
    body = page.locator("body").inner_text()
    rec.step("Send Not helpful with a comment", f"'Feedback saved for query #{qid}'",
             f"Feedback saved for query #{qid}" in body, "message shown" if "Feedback saved" in body else "no message")
    got = rows()
    rec.step("Read back query_feedback", "one row: -1 | verify-cee: wrong period",
             got == ["-1|verify-cee: wrong period"], f"{got}")
    rec.step("The answer stays on the page", "claims and citations still shown after sending",
             citation_links(page).count() > 0, f"{citation_links(page).count()} citation links")
    send_feedback(page, "Helpful", "")
    body = page.locator("body").inner_text()
    rec.step("Send again: Helpful, no comment", "'Feedback updated ... replaces the earlier one'",
             "replaces the earlier one" in body, "message shown" if "replaces the earlier one" in body else "no message")
    got = rows()
    rec.step("Read back query_feedback again", "still one row, now 1 with no comment", got == ["1|"], f"{got}")


UI_INTERNAL_WORDS = re.compile(r"hybrid|rerank|\bFTS\b", re.IGNORECASE)


def feature_search_mode(page, base, rec, ctx):
    """Exact match / Smart search switch (#128). The app opens on Smart search when vectors are on; an fts run
    (--mode fts or no --mode) turns vectors off at launch, so the switch is locked on Exact match."""
    from cee.config import vectors_enabled
    smart_ok = vectors_enabled()
    want_mode = os.environ.get("VERIFY_RETRIEVAL_MODE", "fts")
    want_mode = "hybrid-norerank" if want_mode.startswith("hybrid") and smart_ok else "fts"   # Smart search
    label = {"fts": "Exact match", "hybrid-norerank": "Smart search"}[want_mode]
    page.goto(base)
    wait_idle(page)
    side = page.locator("[data-testid='stSidebar']")
    side.get_by_text("Search mode", exact=True).first.wait_for(timeout=RENDER_TIMEOUT_S * 1000)
    smart = side.get_by_role("radio", name="Smart search")
    # the radios render after the label: wait for both before counting them (#211 review)
    for name in ("Exact match", "Smart search"):
        side.get_by_role("radio", name=name).first.wait_for(state="attached", timeout=RENDER_TIMEOUT_S * 1000)
    rec.step("Look at the sidebar", "both modes listed; Smart search locked when it is not set up",
             side.get_by_role("radio", name="Exact match").count() == 1 and smart.count() == 1
             and (smart_ok or smart.is_disabled()),
             f"vectors {'on' if smart_ok else 'off'}; Smart search {'disabled' if smart.is_disabled() else 'enabled'}")
    if not smart_ok:   # the Smart search "?" tooltip (CSS) says why
        body = page.content()
        rec.step("Read the Smart search tip", "says Smart search is not set up", "Not set up on this computer" in body,
                 "present" if "Not set up on this computer" in body else "missing")
    ask(page, base, ANSWERABLE_Q)
    body = page.locator("body").inner_text()
    rec.step("Ask; read the mode label", f"'Found with: {label}' and 'search: {label}'",
             f"Found with: {label}" in body and f"search: {label}" in body, "labels shown" if f"Found with: {label}" in body else "label missing")
    page.get_by_text("How this answer was built", exact=False).first.click()
    body = page.locator("body").inner_text()
    hit = UI_INTERNAL_WORDS.search(body)
    rec.step("Scan the page text", "no 'hybrid', 'rerank' or 'FTS'", hit is None, f"found {hit.group(0)!r}" if hit else "none found")
    m = re.search(r"Query #(\d+)", body)
    logged = psql(VERIFY_DB, f"SELECT filters->>'retrieval_mode' FROM query_log WHERE query_id = {m.group(1)}") if m else ""
    rec.step("Read back query_log", f"retrieval_mode = {want_mode}", logged == want_mode, f"{logged or 'no row'}")
    if m:
        send_feedback(page, "Helpful", "verify-cee: mode check")
        fb = psql(VERIFY_DB, "SELECT l.filters->>'retrieval_mode' FROM query_feedback f JOIN query_log l USING (query_id) "
                             f"WHERE f.query_id = {m.group(1)}")
        rec.step("Send feedback; read its mode back", f"feedback row linked to a {want_mode} query", fb == want_mode, fb or "no row")


ARCH_HOVER, ARCH_FOCUS = "F", "M"   # #270: Search (hover), Evidence matrix (keyboard focus)


def tip_text(page, mid: str) -> str:
    return " ".join(page.locator(f"#tip-{mid}").inner_text().split())


def _flat(text: str) -> str:
    return " ".join(text.split())


def feature_architecture_page(page, base, rec, ctx):
    from cee.app.architecture import KINDS, MODULES, by_id
    page.goto(base + "architecture")
    wait_for_text(page, ["Every module"], "the Architecture page")
    page.locator("#node-F").wait_for(timeout=RENDER_TIMEOUT_S * 1000)
    body = page.locator("body").inner_text()
    nav = (page.get_by_role("link", name="Architecture").count() > 0
           and page.get_by_role("link", name="Design", exact=True).count() == 0)
    rec.step("Open Architecture from the top navigation", "nav shows Architecture, not Design", nav,
             "Architecture in nav, no Design" if nav else "nav differs")
    missing = [m.label for m in MODULES if page.locator(f"#node-{m.id}").count() != 1 or m.label not in body]
    rec.step("Read the diagram", f"all {len(MODULES)} modules drawn as boxes", not missing,
             f"missing: {missing}" if missing else f"{len(MODULES)} boxes")
    hidden = not any(page.locator(f"#tip-{m.id}").is_visible() for m in MODULES)
    rec.step("Before any hover", "no explanation box is open", hidden, "none open" if hidden else "one is open")
    m = by_id()[ARCH_HOVER]
    page.locator(f"#node-{m.id}").hover()
    page.wait_for_timeout(400)
    tip = tip_text(page, m.id)
    ok = (page.locator(f"#tip-{m.id}").is_visible() and _flat(m.does) in tip and _flat(m.rule) in tip
          and KINDS[m.kind].upper() in tip)
    rec.step(f"Hover over '{m.label}'", f"its box shows what it does, '{KINDS[m.kind]}' and the rule",
             ok, tip[:200] if tip else "no tooltip text")
    page.mouse.move(2, 2)
    page.wait_for_timeout(300)
    m = by_id()[ARCH_FOCUS]
    # Keyboard: from the box before it, Tab moves focus to it, as a keyboard user would.
    order = [x.id for x in MODULES]
    page.locator(f"#node-{order[order.index(m.id) - 1]}").focus()
    page.keyboard.press("Tab")
    page.wait_for_timeout(400)
    focused = page.evaluate("() => document.activeElement && document.activeElement.id")
    tip = tip_text(page, m.id)
    ok = focused == f"node-{m.id}" and page.locator(f"#tip-{m.id}").is_visible() and _flat(m.rule) in tip
    rec.step(f"Tab to '{m.label}' with the keyboard", "focus lands on it and its explanation shows",
             ok, f"focus={focused}; {tip[:160]}")
    page.evaluate("() => document.activeElement && document.activeElement.blur()")
    items = page.locator("ol.arch-list li")
    listed = items.count() == len(MODULES) and all(
        _flat(x.rule) in _flat(items.nth(i).inner_text()) for i, x in enumerate(MODULES))
    rec.step("Read the list under the diagram", f"{len(MODULES)} modules with the same text (touch, screen readers)",
             listed, f"{items.count()} items")
    figures = re.search(r"\$\s?\d|\d[\d,]*\s?(billion|million)", body, re.I)
    rec.step("Look for firm figures", "none on the page", not figures, figures.group(0) if figures else "none")
    # #316 follow-up: a real phone (touch, no hover) in dark mode, as the TL's iPhone at night; then a narrow desktop
    # window, which must keep the four-column diagram
    phone_ctx = page.context.browser.new_context(viewport={"width": 390, "height": 844}, has_touch=True,
                                                 is_mobile=True, color_scheme="dark")
    ph = phone_ctx.new_page()
    shown_page, rec.page = rec.page, ph   # the phone steps' screenshots are the phone's
    try:
        ph.goto(base + "architecture")
        wait_for_text(ph, ["Every module"], "the Architecture page on a phone")
        ph.locator("#node-P").wait_for(timeout=RENDER_TIMEOUT_S * 1000)
        ph.wait_for_timeout(800)
        look = ph.evaluate(
            "() => { const bg = getComputedStyle(document.querySelector('[data-testid=\"stApp\"]')).backgroundColor;"
            " const col = s => getComputedStyle(document.querySelector(s)).color;"
            " const text = ['.arch-principle', '.arch-legend', '.arch-list'].filter(s => col(s) === bg);"
            " const rs = [...document.querySelectorAll('.arch-node')].map(e => e.getBoundingClientRect());"
            " let overlap = 0; for (let i = 0; i < rs.length; i++) for (let j = i + 1; j < rs.length; j++) {"
            "  const a = rs[i], b = rs[j]; if (a.left < b.right && b.left < a.right && a.top < b.bottom && b.top < a.bottom) overlap++; }"
            " const w = document.querySelector('.arch-wrap');"
            " return {invisible: text, overlap, down: rs.every((r, i) => i === 0 || r.top > rs[i - 1].bottom),"
            "  sideways: w.scrollWidth > w.clientWidth + 1}; }")
        rec.step("Phone (390x844, touch, dark mode): open Architecture",
                 "the summary line, legend and module list are readable (not the page's own colour); the boxes stack "
                 "top to bottom with no overlap and no sideways scroll",
                 not look["invisible"] and look["overlap"] == 0 and look["down"] and not look["sideways"],
                 f"text in the background colour={look['invisible']}, overlapping pairs={look['overlap']}, "
                 f"stacked={look['down']}, sideways scroll={look['sideways']}")
        tip_in = ("() => { const t = document.querySelector('#tip-P').getBoundingClientRect(),"
                  " n = document.querySelector('#node-P').getBoundingClientRect();"
                  " return t.height > 0 && t.left >= n.left && t.right <= n.right + 1 && t.bottom <= n.bottom + 1; }")
        ph.locator("#node-P > b").tap()
        ph.wait_for_timeout(300)
        opened = ph.evaluate(tip_in)
        ph.locator("#node-P > b").tap()
        ph.wait_for_timeout(300)
        closed = not ph.evaluate(tip_in)
        ph.locator("#node-P > b").tap()
        ph.wait_for_timeout(300)
        rec.step("Phone: tap 'Plan sub-questions', tap it again, tap a third time",
                 "the first tap opens its explanation inside the box, the second closes it, the third opens it again",
                 opened and closed and ph.evaluate(tip_in),
                 f"open after tap 1={opened}, closed after tap 2={closed}")
    finally:
        rec.page = shown_page
        phone_ctx.close()
    vp = page.viewport_size
    page.emulate_media(color_scheme="dark")
    page.set_viewport_size({"width": 500, "height": 900})
    page.wait_for_timeout(800)
    desk = page.evaluate("() => ({pos: getComputedStyle(document.querySelector('#node-I')).position,"
                         " frames: getComputedStyle(document.querySelector('.arch .grp')).display})")
    rec.step("Desktop window 500 px wide (mouse, dark mode)", "still the four-column diagram (boxes placed on the "
             "canvas, stage frames shown), not the phone layout",
             desk["pos"] == "absolute" and desk["frames"] != "none", f"box position={desk['pos']}, frames={desk['frames']}")
    page.set_viewport_size(vp)
    page.emulate_media(color_scheme="light")
    page.goto(base + "design")
    wait_idle(page)
    page.wait_for_timeout(1000)
    gone = "Design language" not in page.locator("body").inner_text()
    rec.step("Open the old /design address", "the Design gallery is gone", gone,
             "no Design gallery" if gone else "Design gallery still served")


def _save_clip(page, path: Path, top: float, bottom: float) -> None:
    """Streamlit scrolls inside its own container, so the viewport is made tall enough first."""
    main = page.locator('[data-testid="stMainBlockContainer"]').bounding_box()
    page.screenshot(path=str(path), clip={"x": main["x"], "y": top, "width": main["width"], "height": bottom - top})


def _answer_clip(page, path: Path) -> None:
    """From the question box to the meta line under the answer."""
    top = page.get_by_text("Question", exact=True).first.bounding_box()["y"] - 12
    meta = page.get_by_text("LLM called:").last.bounding_box()
    _save_clip(page, path, top, meta["y"] + meta["height"] + 12)


def shots() -> bool:
    """#270: the README images, from the verify instance (mock provider), into the run folder and
    docs/assets (answer, source, gap, architecture). Run after `launch`."""
    from playwright.sync_api import sync_playwright
    st = load_state()
    if not (st and health(st["port"])):
        raise RuntimeError("No verify instance is running. Run: python scripts/verify_cee.py launch")
    out = RUNS / st["run_id"] / "shots"
    out.mkdir(parents=True, exist_ok=True)
    base = f"http://localhost:{st['port']}/"
    with sync_playwright() as p:
        browser = p.chromium.launch()
        page = browser.new_page(viewport={"width": 1400, "height": 2400})
        ask(page, base, ANSWERABLE_Q)
        page.evaluate("() => document.activeElement && document.activeElement.blur()")
        _answer_clip(page, out / "answer.png")
        chunk_id = citation_links(page).first.inner_text().strip()
        page.goto(base + "?chunk=" + quote(chunk_id))
        wait_for_text(page, SOURCE_PAGE_DONE, "the source page")
        wait_for_cited(page, chunk_id)
        top = page.get_by_text("Back to question").first.bounding_box()["y"] - 12
        cited = page.locator(".cee-ctx.cited").first.bounding_box()
        _save_clip(page, out / "source.png", top, cited["y"] + cited["height"] + 16)
        ask(page, base, NO_EVIDENCE_Q)
        page.evaluate("() => document.activeElement && document.activeElement.blur()")
        _answer_clip(page, out / "gap.png")
        page.goto(base + "architecture")
        wait_for_text(page, ["Every module"], "the Architecture page")
        page.set_viewport_size({"width": 1400, "height": 1100})
        page.locator("#node-F").hover()
        page.wait_for_timeout(500)
        box = page.locator(".arch-wrap").bounding_box()
        top = page.locator(".cee-eyebrow").first.bounding_box()["y"] - 16
        _save_clip(page, out / "architecture.png", top, box["y"] + box["height"] + 16)
        browser.close()
    ASSETS.mkdir(parents=True, exist_ok=True)
    for name in ("answer", "source", "gap", "architecture"):
        shutil.copyfile(out / f"{name}.png", ASSETS / f"{name}.png")
        print(f"  {name}.png -> {ASSETS / (name + '.png')}")
    print(f"Shots kept in {out}")
    return True


MOCK_FAIL_NAME = "mock-fail.txt"   # #277: MOCK_FAIL_FILE of the verify app, inside the run folder


def mock_fail_file() -> Path:
    st = load_state()
    return RUNS / st["run_id"] / MOCK_FAIL_NAME


def newest_run_row(answered: bool | None = None) -> dict:
    """The newest query_log row's id, whether it has an answer, and filters.run (#277)."""
    where = "" if answered is None else ("WHERE answer IS NOT NULL" if answered else "WHERE answer IS NULL")
    raw = psql(VERIFY_DB, "SELECT json_build_object('id', query_id, 'answered', answer IS NOT NULL, "
                          f"'run', filters->'run')::text FROM query_log {where} ORDER BY query_id DESC LIMIT 1")
    return json.loads(raw) if raw else {}


def wait_for_row(pred, what: str, timeout_s: float = 15) -> dict:
    """The stopped run's row is written by its worker once it has ended (after the page shows Stopped)."""
    end = time.monotonic() + timeout_s
    row: dict = {}
    while time.monotonic() < end:
        row = newest_run_row()
        if row and pred(row):
            return row
        time.sleep(0.5)
    return row


def feature_ask_stop_retry(page, base, rec, ctx):
    """#277: Stop during the map, Retry after the stop (finished map call reused), Retry after an injected failure."""
    fail = mock_fail_file()
    fail.unlink(missing_ok=True)
    before = newest_run_row().get("id") or 0
    page.goto(base)
    wait_idle(page)
    fill_question(page, TWO_FIRM_Q)
    page.get_by_role("button", name="Ask").click()
    # The verify app's mock map waits MOCK_DELAY_S x (k + 1) per call: map.a1.MS lands at ~1.5 s, map.a1.RJF at ~3 s.
    page.wait_for_function("() => document.body.innerText.includes('EVIDENCE - ')", timeout=RENDER_TIMEOUT_S * 1000)
    shown = page.locator(".cee-claim", has_text="EVIDENCE - ").count()
    stop = page.get_by_role("button", name="Stop")
    rec.step("Ask the two-firm question; look when the first evidence card lands",
             "a Stop button, at least one evidence card, no answer yet",
             stop.count() == 1 and shown >= 1 and "LLM called:" not in page.locator("body").inner_text(),
             f"Stop buttons={stop.count()}, evidence cards={shown}")
    t0 = time.monotonic()
    stop.click()
    try:
        page.wait_for_function("() => document.body.innerText.includes('Stopped while')", timeout=10000)
    except Exception:   # playwright TimeoutError: reported by the step below
        pass
    took = time.monotonic() - t0
    wait_idle(page)   # the old run's elements leave once the rerun is drawn
    body = page.locator("body").inner_text()
    cards = page.locator(".cee-claim", has_text="EVIDENCE - ").count()
    rec.step("Click Stop during the map (#277)",
             "'Stopped while extracting evidence' within 5 s; the evidence card(s) stay; no answer "
             "('LLM called:', no answer block above the evidence, #291), no 'Answer (in progress', no Stop button",
             "Stopped while extracting evidence" in body and took <= 5 and cards >= 1 and "LLM called:" not in body
             and "Answer (in progress" not in body and page.locator(".cee-answer").count() == 0
             and page.get_by_role("button", name="Stop").count() == 0,
             f"stopped after {took:.1f} s, evidence cards={cards}, answer shown={'LLM called:' in body}")
    page.wait_for_timeout(5000)
    body = page.locator("body").inner_text()
    later = page.locator(".cee-claim", has_text="EVIDENCE - ").count()
    rec.step("Wait 5 s after the stop", "no new evidence card, still no answer, Retry offered",
             later == cards and "LLM called:" not in body and page.get_by_role("button", name="Retry").count() == 1,
             f"evidence cards {cards} -> {later}, answer shown={'LLM called:' in body}")
    row = wait_for_row(lambda r: r["id"] > before and not r["answered"], "the stopped row")
    run = row.get("run") or {}
    recs = {(x["id"], x["status"]) for x in run.get("records", [])}
    n_ok = sum(st == "ok" for _, st in recs)
    n_cut = sum(st == "cancelled" for _, st in recs)
    rec.step("Read the newest query_log row (side effect)",
             "answer NULL; filters.run: status stopped, reason stop (the Stop button, not 'page'), stage extract, "
             "map.a1.MS ok, map.a1.RJF cancelled (and map.research, queued behind it), stop_s <= 5",
             row.get("answered") is False and run.get("status") == "stopped" and run.get("stage") == "extract"
             and run.get("reason") == "stop"
             and ("map.a1.MS", "ok") in recs and ("map.a1.RJF", "cancelled") in recs
             and run.get("stop_s") is not None and run["stop_s"] <= 5,   # 0.0 is a valid (fast) stop
             f"row {row.get('id')}: status={run.get('status')}, reason={run.get('reason')}, stage={run.get('stage')}, "
             f"records={sorted(recs)}, "
             f"stop_s={run.get('stop_s')}")
    stopped_id = row.get("id")
    page.get_by_role("button", name="Retry").click()
    wait_for_text(page, ["LLM called:"], "the answer after Retry")
    row = newest_run_row(answered=True)
    run = row.get("run") or {}
    rec.step("Click Retry (#277)",
             f"the answer shows; the newest row: attempt 2, retry_of the stopped row, map reused {n_ok} (the ok calls), "
             f"made map {n_cut} (the cancelled ones) + reduce 1",
             row.get("id", 0) > (stopped_id or 0) and run.get("attempt") == 2 and run.get("retry_of") == stopped_id
             and run.get("reused") == {"map": n_ok} and run.get("made") == {"map": n_cut, "reduce": 1},
             f"row {row.get('id')}: attempt={run.get('attempt')}, retry_of={run.get('retry_of')}, "
             f"reused={run.get('reused')}, made={run.get('made')}")
    # Retry after an injected failure: the mock reduce fails while MOCK_FAIL_FILE names it
    fail.write_text("reduce", encoding="utf-8")
    try:
        page.goto(base)
        wait_idle(page)
        fill_question(page, TWO_FIRM_Q)
        page.get_by_role("button", name="Ask").click()
        wait_for_text(page, ["The answer could not be built"], "the injected failure")
        body = page.locator("body").inner_text()
        rec.step("Ask again with an injected reduce failure (MOCK_FAIL_FILE)",
                 "'The answer could not be built ... injected reduce failure', a Retry button, no answer",
                 "injected reduce failure" in body and "LLM called:" not in body
                 and page.get_by_role("button", name="Retry").count() == 1,
                 next((l for l in body.splitlines() if "could not be built" in l), "")[:200])
        failed = wait_for_row(lambda r: not r["answered"] and (r.get("run") or {}).get("status") == "failed",
                              "the failed row")
    finally:
        fail.unlink(missing_ok=True)
    page.get_by_role("button", name="Retry").click()
    wait_for_text(page, ["LLM called:"], "the answer after Retry")
    row = newest_run_row(answered=True)
    run = row.get("run") or {}
    frun = failed.get("run") or {}
    rec.step("Remove the injected failure; click Retry (#277)",
             f"the answer shows; failed row: stage synthesize; newest row: every map call reused ({n_ok + n_cut}), "
             "made reduce 1",
             frun.get("stage") == "synthesize" and run.get("retry_of") == failed.get("id")
             and run.get("reused") == {"map": n_ok + n_cut} and run.get("made") == {"reduce": 1},
             f"failed row {failed.get('id')} stage={frun.get('stage')}; row {row.get('id')}: "
             f"retry_of={run.get('retry_of')}, reused={run.get('reused')}, made={run.get('made')}")


# ---------- #303: no provider or model name on the page ----------

def provider_words(text: str, data=()) -> list[str]:
    from cee.app.demo.replay import load_fixture, model_ids, provider_words as scan
    return scan(text, list(data), model_ids(load_fixture()))


def page_provider_words(page, data=()) -> list[str]:
    """#303: provider or model names in the page's visible text. Corpus text is data, not page wording: the evidence
    cards and the answer's sentences (both quote stored passages, which may name a firm's AI partner) are hidden
    while the text is read, and any `data` strings are removed."""
    text = page.evaluate("""() => { const els = [...document.querySelectorAll('.cee-claim, .cee-answer, .cee-passage')];
        const was = els.map(e => e.style.display); els.forEach(e => e.style.display = 'none');
        const s = document.body.innerText; els.forEach((e, i) => e.style.display = was[i]); return s; }""")
    return provider_words(text, data)

# ---------- ask-demo (#299, #301) ----------

DEMO_EMPTY = "No question yet"
DEMO_TYPED_Q = "Merrill standalone profitability"   # typed, not listed: matched to Q30 (close wording)
DEMO_TELL_RE = re.compile(r"\b(demo|prepared|replay\w*)\b", re.IGNORECASE)


def demo_combo(page):
    """The one "Question" combo box (#301): typeable, with a dropdown of the 30 questions."""
    box = page.locator(".st-key-demo_question input").first
    box.wait_for(state="visible", timeout=RENDER_TIMEOUT_S * 1000)
    return box


def demo_type(page, text: str) -> dict:
    """#303: type into the combo box as a presenter does; what is visible then: the box's value, the listed options
    shown, and whether any visible text says "Add:" (Streamlit's new-option row, hidden by CSS)."""
    box = demo_combo(page)
    box.click()
    page.keyboard.type(text)
    page.wait_for_timeout(400)   # the list filters as you type
    return page.evaluate("""() => { const shown = [...document.querySelectorAll('[role=option]')].filter(
        o => o.getBoundingClientRect().height > 0 && getComputedStyle(o).visibility !== 'hidden');
        return {value: document.querySelector('.st-key-demo_question input').value,
                shown: shown.map(o => o.innerText), add: document.body.innerText.includes('Add:')}; }""")


def demo_enter(page, mark: bool = False) -> None:
    """#303: press Enter on typed text: Streamlit commits it as a new option and the page runs it at once (#301).
    mark=True sets window.__ceeT0 just before."""
    if mark:
        page.evaluate("() => { window.__ceeT0 = performance.now(); }")
    page.keyboard.press("Enter")
    wait_idle(page)
    if page.locator("[role=option]").count():   # a list still open would cover the page
        page.mouse.click(5, page.viewport_size["height"] // 2)   # a click on empty space closes it (Escape clears)
        page.wait_for_function("() => !document.querySelector('[role=option]')", timeout=RENDER_TIMEOUT_S * 1000)


def demo_choose(page, text: str) -> None:
    """Type into the combo box and choose the listed question (exact text)."""
    box = demo_combo(page)
    box.click()
    page.keyboard.type(text)
    page.get_by_role("option", name=text, exact=True).first.click()
    wait_idle(page)
    if page.locator("[role=option]").count():   # after a new option the list stays open over the Ask button;
        page.mouse.click(5, page.viewport_size["height"] // 2)   # a click on empty space closes it (Escape clears)
        page.wait_for_function("() => !document.querySelector('[role=option]')", timeout=RENDER_TIMEOUT_S * 1000)


def demo_wait_done(page, qid: str) -> float:
    """Wait for the footer of that question's answer (its container key names the question; not visible text); the
    seconds since window.__ceeT0 (set just before the Ask click), measured in the browser."""
    page.wait_for_selector(f".st-key-cee-answer-meta-{qid}", timeout=RENDER_TIMEOUT_S * 1000)
    took = page.evaluate("() => (performance.now() - window.__ceeT0) / 1000")
    wait_idle(page)
    return took


def demo_click_ask(page) -> None:
    page.evaluate("() => { window.__ceeT0 = performance.now(); }")
    page.get_by_role("button", name="Ask").click()


def demo_tells(page, data: list[str]) -> list[str]:
    """#301: demo / prepared / replay words in the page's visible text, the Demo toggle's own label left out and the
    fixture's data (question texts, cards, the W12 planner's aspect wording) removed first. Case and spacing are
    normalised, as CSS may upper-case a label."""
    text = page.evaluate("""() => { const t = document.querySelector('.st-key-cee-demo'); const d = t ? t.style.display : '';
        if (t) t.style.display = 'none'; const s = document.body.innerText; if (t) t.style.display = d; return s; }""")

    def norm(s: str) -> str:
        return " ".join(str(s).casefold().split())
    text = norm(text)
    for d in sorted({norm(x) for x in data if x}, key=len, reverse=True):
        text = text.replace(d, " ")
    return [m.group(0) for m in DEMO_TELL_RE.finditer(text)]


def query_log_count() -> int:
    return int(psql(VERIFY_DB, "SELECT count(*) FROM query_log").strip() or 0)


def feature_ask_demo(page, base, rec, ctx):
    from cee.app.demo.replay import load_fixture
    fixture = load_fixture()
    fx = {e["id"]: e for e in fixture["questions"]}
    data = []
    for e in fixture["questions"]:
        data += [e["text"], *(e.get("aspects") or [])]
        data += [c.get(k, "") for c in e.get("cards") or [] for k in ("text", "label", "quote", "passage")]
    rows_before = query_log_count()
    page.goto(base + "?demo=1")
    wait_for_text(page, [DEMO_EMPTY], "the Ask page")
    toggle = page.locator(".st-key-cee-demo")
    vp = page.viewport_size

    def place() -> dict:
        # where the toggle is: inside the sidebar, below every other sidebar widget, on screen or not
        return toggle.evaluate(
            "e => { const r = e.getBoundingClientRect(), s = getComputedStyle(e), sb = e.closest('[data-testid=\"stSidebar\"]');"
            " const others = sb ? [...sb.querySelectorAll('[data-testid=\"stElementContainer\"], [data-testid=\"stHeading\"]')]"
            "   .filter(x => !e.contains(x) && x.getBoundingClientRect().height > 0) : [];"
            " const below = others.filter(x => x.getBoundingClientRect().top > r.top + 1).length;"
            " return {o: s.opacity, in_sidebar: !!sb, below: below, on_screen: r.right > 0 && r.width > 0}; }")
    sidebar_state = "document.querySelector('[data-testid=\"stSidebar\"]').getAttribute('aria-expanded')"
    c = place()
    checked = toggle.locator("input[type=checkbox]").is_checked()
    rec.step("Open the app with ?demo=1 (sidebar open)",
             "the Demo toggle is on, muted (opacity < 1), the last item in the sidebar",
             checked and float(c["o"]) < 1 and c["in_sidebar"] and c["below"] == 0 and c["on_screen"],
             f"checked={checked}, opacity={c['o']}, in sidebar={c['in_sidebar']}, widgets below it={c['below']}, "
             f"viewport={vp}")
    page.locator("[data-testid='stSidebar']").hover()
    page.locator("[data-testid='stSidebarCollapseButton'] button, "
                 "[data-testid='stSidebar'] [data-testid='stBaseButton-headerNoPadding']").first.click()
    page.wait_for_function(f"() => {sidebar_state} === 'false'", timeout=RENDER_TIMEOUT_S * 1000)
    page.wait_for_timeout(600)   # the slide-out animation
    c2 = place()
    rec.step("Collapse the sidebar", "the toggle goes with it: nothing of it on screen",
             not c2["on_screen"], f"on screen={c2['on_screen']}")
    # phone size: the sidebar starts closed (no toggle in sight); it opens from the top-left button and a left
    # swipe on it closes it again
    page.set_viewport_size({"width": 390, "height": 844})
    page.goto(base + "?demo=1")
    wait_for_text(page, [DEMO_EMPTY], "the Ask page")
    page.wait_for_timeout(600)
    p0 = (page.evaluate(f"() => {sidebar_state}"), place()["on_screen"])
    page.locator("[data-testid='stExpandSidebarButton']").first.click()
    page.wait_for_function(f"() => {sidebar_state} === 'true'", timeout=RENDER_TIMEOUT_S * 1000)
    page.wait_for_timeout(600)
    p1 = place()["on_screen"]
    page.evaluate("() => { const sb = document.querySelector('[data-testid=\"stSidebar\"]');"
                  " const el = sb.querySelector('label, p') || sb;"
                  " const t = (x, y) => new Touch({identifier: 1, target: el, clientX: x, clientY: y});"
                  " el.dispatchEvent(new TouchEvent('touchstart', {bubbles: true, touches: [t(250, 400)], changedTouches: [t(250, 400)]}));"
                  " el.dispatchEvent(new TouchEvent('touchend', {bubbles: true, touches: [], changedTouches: [t(120, 410)]})); }")
    page.wait_for_timeout(800)
    p2 = page.evaluate(f"() => {sidebar_state}")
    rec.step("Phone size (390x844): open ?demo=1, open the sidebar from the top-left button, swipe it left",
             "on arrival the sidebar is closed and the toggle is not on screen; opened, the toggle is at its bottom; "
             "the left swipe closes the sidebar",
             p0 == ("false", False) and p1 and p2 == "false",
             f"on arrival sidebar expanded={p0[0]}, toggle on screen={p0[1]}; after the button toggle on screen={p1}; "
             f"after the swipe sidebar expanded={p2}")
    page.set_viewport_size(vp)
    page.goto(base + "?demo=1")
    wait_for_text(page, [DEMO_EMPTY], "the Ask page")
    if page.evaluate(f"() => {sidebar_state}") != "true":
        page.locator("[data-testid='stExpandSidebarButton']").first.click()
        page.wait_for_function(f"() => {sidebar_state} === 'true'", timeout=RENDER_TIMEOUT_S * 1000)
    page.wait_for_timeout(600)
    combo = demo_combo(page)
    label = combo.get_attribute("aria-label")
    text_inputs = page.locator("[data-testid='stMain'] [data-testid='stTextInput']").count()
    combo.click()
    page.wait_for_function("() => document.querySelectorAll('[role=option]').length > 0",
                           timeout=RENDER_TIMEOUT_S * 1000)
    options = [o.inner_text() for o in page.get_by_role("option").all()]
    first_q = fixture["questions"][0]["text"]
    rec.step("Click the Question box", "one combo box labelled 'Question' (no other question widget) whose dropdown "
             "lists the questions, without ids",
             label == "Question" and text_inputs == 0 and bool(options) and options[0] == first_q
             and not any(re.match(r"Q\d+\b", o) for o in options),
             f"label={label!r}, other text inputs={text_inputs}, options shown={len(options)}, first={options[:1]}")
    page.keyboard.press("Escape")
    demo_choose(page, fx[DEMO_TRAP_Q]["text"])
    demo_click_ask(page)
    page.wait_for_function("() => document.querySelector('[data-testid=\"stProgress\"]') && "
                           "document.body.innerText.includes('Plan:')", timeout=RENDER_TIMEOUT_S * 1000)
    body = page.locator("body").inner_text()
    bar = page.locator("[data-testid='stProgress']").count()
    answer_now = page.locator(".cee-behavior").count()
    rec.step(f"Choose {DEMO_TRAP_Q} in the dropdown and click Ask; look while it runs",
             "the progress bar and the plan line, no answer yet",
             bar > 0 and "Plan:" in body and answer_now == 0,
             f"bar={bar}, plan={'Plan:' in body}, answer shown={answer_now > 0}")
    page.wait_for_function("() => document.querySelectorAll('.cee-claim').length > 0", timeout=RENDER_TIMEOUT_S * 1000)
    cards = page.locator(".cee-claim").count()
    answer_now = page.locator(".cee-behavior").count()
    body = page.locator("body").inner_text()
    page.locator(".cee-claim").first.scroll_into_view_if_needed()
    rec.step("Look again as the evidence lands", "'Evidence so far' with at least one card; the answer not yet shown",
             cards > 0 and answer_now == 0 and "Evidence so far" in body,
             f"cards={cards}, answer shown={answer_now > 0}")
    took = demo_wait_done(page, DEMO_TRAP_Q)
    page.locator(".cee-behavior").first.scroll_into_view_if_needed()
    links = page.locator(".st-key-cee-demo-answer a[href^='#cee-ev-']")
    hrefs = [links.nth(i).get_attribute("href") for i in range(links.count())]
    missing = sorted({h for h in hrefs if not page.locator(f"[id='{h[1:]}']").count()})
    n_cards = len(fx[DEMO_TRAP_Q]["cards"])
    shown = page.locator("[id^='cee-ev-']").count()
    rec.step("Wait for the full answer", f"the answer with [n] links to existing cards; {n_cards} evidence cards; "
             f"Ask to full answer <= {DEMO_MAX_S:g} s",
             bool(hrefs) and not missing and shown == n_cards and took <= DEMO_MAX_S,
             f"Ask to full answer {took:.2f} s; footnote links={len(hrefs)}, without a card={missing}, cards={shown}")
    link = links.first
    href = link.get_attribute("href")
    link.click()
    page.wait_for_timeout(300)
    target = page.evaluate("() => (document.querySelector(':target') || {}).id || null")
    rec.step("Click the first footnote", f"the page jumps to its evidence card ({href})", target == href[1:],
             f"location target={target}")
    page.evaluate("() => window.scrollTo(0, 0)")
    found = demo_tells(page, data)
    named = page_provider_words(page, data)   # #303
    trace = page.locator("[data-testid='stExpander'] summary").first.inner_text() if \
        page.locator("[data-testid='stExpander'] summary").count() else ""
    rec.step("Read the whole page (full-page screenshot)",
             "no word 'demo', 'prepared' or 'replay' outside the toggle label; no provider or model name "
             "(deepseek, anthropic, openai, claude, mock, a model id, 'model:'; #303); the trace and footer use live "
             "wording",
             not found and not named and "How this answer was built" in trace,
             f"tell words={found}; provider names={named}; trace label={trace.split(chr(10))[-1][:80]!r}")
    # phone size: no source id is squeezed into a narrow column (the #-before bug: 45 px wide, 6 lines); a long id
    # may break once at a hyphen; every chip stays inside its card
    page.set_viewport_size({"width": 390, "height": 844})
    page.wait_for_timeout(800)
    chips = page.evaluate(
        "() => [...document.querySelectorAll('.cee-claim .cee-chip')].map(ch => {"
        " const id = ch.querySelector('a, .id'), card = ch.closest('.cee-claim').getBoundingClientRect();"
        " const lh = parseFloat(getComputedStyle(id).lineHeight) || 20;"
        " return {lines: Math.round(id.getBoundingClientRect().height / lh), width: id.getBoundingClientRect().width,"
        "         inside: ch.getBoundingClientRect().right <= card.right + 1}; })")
    bad = [i for i, c in enumerate(chips) if c["lines"] > 2 or c["width"] < 100 or not c["inside"]]
    rec.step("Phone size (390x844): look at the evidence cards",
             "every source id at least 100 px wide and at most 2 lines (a long id breaks at a hyphen), every chip "
             "inside its card (the tier label may sit on its own line)",
             bool(chips) and not bad, f"chips={len(chips)}, not fitting={bad}")
    page.set_viewport_size(vp)
    lines = open_trace(page)
    names_in_trace = provider_words(" | ".join(lines), data)
    rec.step("Open the trace (#303)", "every step line, the plan line too, names no provider or model",
             bool(lines) and not names_in_trace, f"lines={len(lines)}; names={names_in_trace}; " + " / ".join(lines)[:300])
    meta = page.locator(f".st-key-cee-answer-meta-{DEMO_TRAP_Q}").inner_text().strip()
    shape = re.fullmatch(r"Query #(\d+) \| firms: [^|]+ \| filters: [^|]+ \| \d+ passages found \| "
                         r"LLM called: True", meta)   # #303: no model field
    feedback_before = int(psql(VERIFY_DB, "SELECT count(*) FROM query_feedback").strip() or 0)
    sent = ""
    if shape:
        send_feedback(page, "Helpful", "verify-cee demo")
        body = page.locator("body").inner_text()
        sent = f"Feedback saved for query #{shape.group(1)}." if f"Feedback saved for query #{shape.group(1)}." in body             else ""
    feedback_after = int(psql(VERIFY_DB, "SELECT count(*) FROM query_feedback").strip() or 0)
    rec.step("Read the footer and send feedback", "live's footer fields (Query #, firms, filters, passages, LLM "
             "called; no model field, #303) and live's feedback answer; no feedback row written",
             bool(shape) and bool(sent) and feedback_after == feedback_before,
             f"footer={meta[:140]!r}; message={sent!r}; query_feedback rows {feedback_before} -> {feedback_after}")
    page.locator(".st-key-cee-demo-answer").first.scroll_into_view_if_needed()
    body = page.locator("body").inner_text()
    rec.step(f"Read the {DEMO_TRAP_Q} trap answer (Merrill only)",
             "the caveat 'GWIM is not Merrill' is shown and the answer opens on Merrill",
             "GWIM is not Merrill" in body and fx[DEMO_TRAP_Q]["answer_md"].startswith("Merrill"),
             next((ln for ln in body.splitlines() if "GWIM is not Merrill" in ln), "")[:160])
    seen = demo_type(page, DEMO_TYPED_Q)
    rec.step(f"Type '{DEMO_TYPED_Q}' in the Question box (screenshot before Enter, #303)",
             "the typed text in the box; the list shows only matching questions; no 'Add:' text anywhere",
             seen["value"] == DEMO_TYPED_Q and not seen["add"] and not any(s.startswith("Add:") for s in seen["shown"]),
             f"value={seen['value']!r}; options shown={seen['shown']}; 'Add:' visible={seen['add']}")
    demo_enter(page, mark=True)   # Enter on typed text runs Ask at once (#301)
    took = demo_wait_done(page, DEMO_DECLINE_Q)
    heads = page.locator(".cee-behavior h2")
    heading = heads.first.inner_text() if heads.count() else ""
    paras = page.locator(".st-key-cee-demo-answer p")
    first = paras.first.inner_text() if paras.count() else ""
    page.locator(".cee-behavior").first.scroll_into_view_if_needed()
    rec.step(f"Press Enter on '{DEMO_TYPED_Q}' (not a listed question; no Ask click)",
             f"matched to {DEMO_DECLINE_Q}: 'Not in the corpus', the answer opens by saying the standalone figure is "
             f"not reported; <= {DEMO_MAX_S:g} s",
             heading == "Not in the corpus" and " not " in first and took <= DEMO_MAX_S,
             f"heading={heading!r}; {took:.2f} s; first sentence: {first[:160]}")
    seen = demo_type(page, DEMO_NO_MATCH_Q)
    rec.step(f"Type '{DEMO_NO_MATCH_Q}' (matches no listed question; screenshot before Enter, #303)",
             "the typed text in the box, no list and no 'Add:' text",
             seen["value"] == DEMO_NO_MATCH_Q and not seen["add"] and not seen["shown"],
             f"value={seen['value']!r}; options shown={seen['shown']}; 'Add:' visible={seen['add']}")
    demo_enter(page)
    wait_for_text(page, ["No stored document matches this question"], "the no-evidence result")
    heads = page.locator(".cee-behavior h2")
    heading = heads.first.inner_text() if heads.count() else ""
    found = demo_tells(page, data)
    named = page_provider_words(page, data)
    rec.step("Press Enter: the question matches none", "the live 'No evidence' result, no demo wording and no "
             "provider or model name", heading == "No evidence" and not found and not named,
             f"heading={heading!r}; tell words={found}; provider names={named}")
    page.locator(".st-key-cee-demo").get_by_text("Demo", exact=True).click()
    wait_for_text(page, [DEMO_EMPTY], "the live Ask page")
    page.wait_for_function("() => !document.querySelector('.st-key-demo_question')", timeout=RENDER_TIMEOUT_S * 1000)
    live = page.locator(".st-key-live_question").count() == 1
    rec.step("Switch the Demo toggle off", "the live Ask page: the live Question combo box, not the demo one", live,
             f"live combo box={live}")
    rows_after = query_log_count()
    rec.step("Count query_log rows", "no new row: demo mode never ran the answer flow",
             rows_after == rows_before, f"before={rows_before}, after={rows_after}")

DRIVERS = {"ask-answer": feature_ask_answer, "ask-layout": feature_ask_layout, "ask-progress": feature_ask_progress,
           "open-citation": feature_open_citation,
           "gap-path": feature_gap_path, "invalid-chunk": feature_invalid_chunk,
           "download-document": feature_download_document, "coverage": feature_coverage,
           "filters": feature_filters, "feedback": feature_feedback,
           "search-mode": feature_search_mode, "architecture-page": feature_architecture_page, "ask-demo": feature_ask_demo,
           "ask-stop-retry": feature_ask_stop_retry}


def drive(features: list[str]) -> bool:
    from playwright.sync_api import sync_playwright
    st = load_state()
    if not (st and health(st["port"])):
        raise RuntimeError("No verify instance is running. Run: python scripts/verify_cee.py launch")
    run_dir = RUNS / st["run_id"]
    base = f"http://localhost:{st['port']}/"
    results, ctx = [], {}
    with sync_playwright() as p:
        browser = p.chromium.launch()
        page = browser.new_page(viewport={"width": 1280, "height": 900}, accept_downloads=True)
        for f in features:
            print(f"{f}:")
            rec = Recorder(run_dir, f, page)
            try:
                DRIVERS[f](page, base, rec, ctx)
            except Exception as e:
                rec.step(f"Run {f}", "no error", False, f"{type(e).__name__}: {str(e)[:200]}")
            with open(run_dir / "steps.jsonl", "a", encoding="utf-8") as out:
                for s in rec.steps:
                    out.write(json.dumps(s) + "\n")
            results.append({"feature": f, "status": rec.status})
        browser.close()
    from cee.config import settings, vectors_enabled  # loads .env as the app does; the app inherits it
    # the app's mode: --mode when given, else RETRIEVAL_MODE as the app reads it
    summary = {**st, "retrieval_mode": os.environ.get("VERIFY_RETRIEVAL_MODE") or settings().retrieval_mode,
               "cee_vectors": "on" if vectors_enabled() else "off", "results": results,
               "finished": datetime.now().isoformat(timespec="seconds")}
    (run_dir / "summary.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    print(f"\nSnapshot: {st.get('snapshot')}  Commit: {st['head'][:7]}  Retrieval: {summary['retrieval_mode']}  Vectors: {summary['cee_vectors']}")
    print("SUMMARY  " + "  ".join(f"{r['feature']}={r['status']}" for r in results))
    print(f"Evidence: {run_dir}")
    return all(r["status"] != "FAIL" for r in results)


# ---------- main ----------

def set_source_db(name: str) -> None:
    global SOURCE_DB, VERIFY_DB
    SOURCE_DB, VERIFY_DB = name, ("cee_verify" if name == "cee" else f"{name}_verify")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("command", choices=["doctor", "launch", "drive", "cleanup", "run", "shots"])
    ap.add_argument("features", nargs="*", help=f"default: all of {', '.join(FEATURES)}")
    ap.add_argument("--port", type=int, default=PORT)
    ap.add_argument("--mode", choices=["fts", "hybrid"], help="search mode for the app (RETRIEVAL_MODE); default: .env")
    ap.add_argument("--source-db", default=SOURCE_DB,
                    help=f"database to copy (default {SOURCE_DB}); the copy is <source-db>_verify")
    a = ap.parse_args()
    if not re.fullmatch(r"[a-z_][a-z0-9_]*", a.source_db):
        ap.error("--source-db: lower-case letters, digits and _ only")
    set_source_db(a.source_db)
    if a.mode:
        os.environ["VERIFY_RETRIEVAL_MODE"] = a.mode
    unknown = [f for f in a.features if f not in DRIVERS]
    if unknown:
        ap.error(f"unknown feature(s) {unknown}; choose from {FEATURES}")
    features = a.features or FEATURES
    try:
        if a.command == "doctor":
            return 0 if doctor(a.port) else 1
        if a.command == "launch":
            launch(a.port)
            return 0
        if a.command == "drive":
            return 0 if drive(features) else 1
        if a.command == "cleanup":
            cleanup()
            return 0
        if a.command == "shots":
            return 0 if shots() else 1
        if not doctor(a.port):
            return 1
        try:
            launch(a.port)
            ok = drive(features)
        finally:
            cleanup()
        print("VERIFY " + ("PASS" if ok else "FAIL"))
        return 0 if ok else 1
    except RuntimeError as e:
        print(f"ERROR: {e}")
        return 1


if __name__ == "__main__":
    sys.exit(main())
