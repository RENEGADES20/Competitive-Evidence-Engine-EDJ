# Competitive Evidence Engine

A prototype that assembles and cites the public evidence behind a strategic question about
a wealth-management competitive set. Someone asks a question in plain language; the system
answers from a pre-built corpus of stored documents, and every claim links to the document
and passage it came from. When the corpus does not hold the evidence, it says so and names
the source that would fill the gap.

Built by a 7-person student team for the strategy function of a wealth-management firm
(referred to here as "the home firm"). Public sources only.

<p align="center">
  <img src="docs/assets/demo.gif" width="860"
       alt="Asking about Merrill's advisor strategy: the answer cites a BAC 10-K passage from the GWIM segment, and the citation opens the stored passage">
</p>

<table>
  <tr>
    <td width="50%"><img src="docs/assets/answer.png" alt="Ask page on the mock provider: the question about Edward Jones's financial advisors, a claim quoted from the stored 10-K with its citation chip (chunk ID and tier), and the coverage note"></td>
    <td width="50%"><img src="docs/assets/source.png" alt="Source view: the stored passage behind a citation, highlighted among its neighbours, with section, chunk ID and filing date"></td>
  </tr>
  <tr>
    <td align="center"><sub>Every claim carries its citations.</sub></td>
    <td align="center"><sub>Every citation opens the stored passage it came from.</sub></td>
  </tr>
  <tr>
    <td width="50%"><img src="docs/assets/gap.png" alt="No-evidence answer: the corpus holds no LPL Financial documents, and the sources that would fill the gap are named"></td>
    <td width="50%"><img src="docs/assets/architecture.png" alt="Architecture page: the pipeline diagram with data, code and AI steps; hovering the Search box explains that firm, segment and time filters are SQL WHERE clauses"></td>
  </tr>
  <tr>
    <td align="center"><sub>No evidence is a valid answer: it names what is missing.</sub></td>
    <td align="center"><sub>The Architecture page explains each module on hover or keyboard focus.</sub></td>
  </tr>
</table>

<sub>Screenshots are from the running app on the mock provider (`LLM_PROVIDER=mock`, 2026-11-21,
snapshot `corpus-2026-11-19`). The mock quotes the top retrieved passages instead of writing an
answer, so they show retrieval, citations and the gap path, not answer quality.</sub>

## How it works

```mermaid
flowchart LR
    subgraph Build["Corpus (built ahead of time)"]
        direction TB
        S["Public sources<br/>filings, decks, calls, press, research"] --> I["Ingest<br/>parse, chunk, tag firm, segment, date"]
        I --> DB[("Postgres<br/>documents, chunks, manifest; dated snapshots")]
    end
    subgraph Find["1. Find the evidence"]
        direction TB
        Q["Question<br/>plain language"] --> R["Resolve firms<br/>aliases, segments, time window"]
        R --> P["Plan sub-questions<br/>aspects x firms"]
        P --> F["Search<br/>per sub-question, filters in SQL"]
    end
    subgraph Read["2. Read it, decide in code"]
        direction TB
        X["Extract per firm<br/>fact, not disclosed, not found, other figure"] --> C["Re-search<br/>empty cells, one round"]
        C --> M["Evidence matrix<br/>behavior, definitions, caveats"]
    end
    subgraph Write["3. Write and check"]
        direction TB
        W["Write the answer<br/>from the matrix only"] --> K["Check<br/>citations, numbers, caveats, gaps"]
        K --> U["Streamlit app<br/>answer, sources, coverage"]
    end
    DB --> F
    F --> X
    M --> W
    subgraph Legend
        direction TB
        k1[("Data")]
        k2["Code step"]
        k3["AI step"]
        k4["AI + code step"]
    end
    classDef data fill:#ECEAE3,stroke:#57534E,color:#1C2321
    classDef code fill:#FFFFFF,stroke:#1C2321,stroke-width:2px,color:#1C2321
    classDef ai fill:#D4F53C,stroke:#1C2321,color:#1C2321
    classDef aicode fill:#D4F53C,stroke:#1C2321,stroke-width:2px,stroke-dasharray:5 3,color:#1C2321
    class S,DB,Q,k1 data
    class I,R,F,M,K,U,k2 code
    class X,W,k3 ai
    class P,C,k4 aicode
```

The corpus is built ahead of time: public sources are parsed, cut into passages that never cross
a section, tagged with firm, segment and date, and stored in Postgres as a dated snapshot. A
question then goes through three phases (ADR-021):

1. **Find the evidence.** Code resolves the firms, segments and time window from
   `config/entities.yaml`. The planner (AI) names the aspects the question asks about, and code
   expands firms x aspects into sub-questions. Each sub-question is searched with the firm, segment
   and time filters as SQL `WHERE` clauses (full-text search on `main`, hybrid on `exp/hybrid`).
2. **Read it, decide in code.** One extraction call per firm (AI) fills a cell per sub-question:
   fact, not disclosed, not found, or a different quantity. Cells left empty get one corrective
   re-search and re-extraction. Code builds the evidence matrix and decides the answer's
   behavior, the metric definitions (`config/metric_definitions.yaml`), what may be computed, the
   caveats and the gaps.
3. **Write and check.** One reduce call (AI) writes the answer from the matrix only, or code
   writes it when no call is needed (a refusal, nothing to cite). Code then checks that every
   citation is a retrieved chunk ID (unmatched ones are flagged, not dropped), checks the figures,
   inserts the caveats and names each gap with the source that would fill it.

**AI reads and writes; code decides and checks.** The app's Architecture page shows the same
diagram and explains each module on hover. The rules behind the design are in
[CLAUDE.md](CLAUDE.md); the details in [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).

## Example: a firm that does not file on its own

Merrill has no filings of its own; it is reported inside Bank of America's Global Wealth &
Investment Management (GWIM) segment, which also holds the private bank. A question about
Merrill is handled like this:

```text
Question   What is Merrill's advisor growth strategy, and how has it changed?
Resolved   firms: MER
Filter     entity = MER  OR  (entity = BAC AND segment IN ('GWIM', 'Merrill'))   -- SQL, not prompt
Citation   BAC-10K-2025#246   "BAC 10-K - GWIM segment 2025-12-31 [filing]"
Caveat     GWIM is not Merrill: the segment also includes Bank of America Private Bank.
           (inserted by code from config/entities.yaml)
```

The label always reads "BAC 10-K - GWIM segment", never "Merrill 10-K", and BAC passages
outside GWIM never reach a Merrill answer. Asked about a firm with no stored documents, the
engine answers "No evidence" and lists the filings that would close the gap
([second screenshot](docs/assets/gap.png)).

## Status

As of 2026-11-30.

**Current version (W12, #272).** Answers use DeepSeek `deepseek-v4-pro` with the map-reduce flow
(planner off, map and reduce at reasoning effort low). On the 30-question bank, snapshot
`corpus-2026-11-19`, adjudicated: **24/30** with full-text search on `main` and **23/30** with
`hybrid-norerank` on `exp/hybrid` (2026-11-22). One question takes about 3 minutes end to end
(median 184 s; the first cited evidence shows after about 18 s) and costs about $0.52 off-peak.
Later experiments (prefix cache #283, reduce prompts v6 to v9) did not beat it and are off by default.
The Ask page also has a **demo mode** that replays prepared answers to the 30 questions in a few
seconds with no model call ([docs/RUN.md](docs/RUN.md), "Demo mode").

**Two search modes.** `main` searches with keywords (full-text search, "Exact match"). The branch
`exp/hybrid` adds "Smart search" (keywords + meaning). The sidebar of the Ask page shows a
**Search mode** switch on both: on `main` it is locked on Exact match and points to the branch.
How to switch: [Hybrid search](#hybrid-search-branch-exphybrid) below.

The history below explains how the scores got here.

**Corpus.** Snapshot `corpus-2026-11-19` (#216) holds all 224 documents in `main`'s manifest
and 21,161 passages: SEC filings, Form ADV Part 2A brochures (#55), supplements, monthly
metrics, investor-day and quarterly decks, call transcripts, press releases, 90 days of trade
press (#57), advisor web pages and research reports. New in it: the last supplement pages that
print an advisor count for Morgan Stanley (4Q2020) and Bank of America (4Q2023), and Form ADV
Part 1A employee counts for the Morgan Stanley, Merrill and Schwab advisory firms, stored as
verbatim page extracts (#216). PDF passages carry the page they are on (#84); call transcripts
are cut by speaker turn, so a question and its answer are separate passages (#107). Gate 4 ran
on `corpus-2026-11-17` (219 documents, #200); the frozen Gate 3 corpus is `corpus-2026-11-16`
(137 documents, #120).

**Retrieval check (automated, not a gate score).** `scripts/eval_run.py` runs the 30
questions with the mock model and checks whether search returns the expected passages
and whether gap questions stay clear of wrong evidence. Latest run: 2026-11-19, snapshot
`corpus-2026-11-19`, `--as-of 2026-11-17`, the app's search budget and question planner:
29 PASS / 1 FAIL (Q19); document recall 0.937 on the tier-1 questions with an answer key;
gap questions refused correctly 5 of 5; no wrong-firm passage; 0 paid calls. This is the new
baseline (`evals/baselines/corpus-2026-11-19/`); each question's status and recall equal the same check
on `corpus-2026-11-17` (`evals/baselines/corpus-2026-11-17/`, kept for Gate 4).

**Gate scores.** Each answer is scored at acting quality (one the project lead would forward
with his name on it), per [docs/BRIEF.md](docs/BRIEF.md). Gate 3, checked in week 8 at the
corpus freeze (#120): any 18 of the 30 questions at acting quality, citations resolve. It was
scored **16/30** on `corpus-2026-11-16` (real run, scored by the TL agent, PR #195). Gate 4,
checked in week 11 (#121): at least 21 of 30, and the project lead used it unsupervised at
least once. It was scored **21/30** on the final snapshot `corpus-2026-11-17` (real run on
2026-11-18, scored by the TL agent; tier 1: 12/18), after the fixes #203, #204 and #205; the
unsupervised-use part is not checked here. All 30 answers with citations, scores and known gaps:
[docs/results/gate4-report.md](docs/results/gate4-report.md). After the W10 changes (search
budget, question planner, per-part gaps, headcount sources), the same 30 questions scored
**24/30** on `corpus-2026-11-19` (real run on 2026-11-19, scored by the TL agent; tier 1: 14/18;
ten questions read twice in review: the first read gave 25/30, the second read failed Q19 and the
TL kept it as FAIL): [docs/results/w10-report.md](docs/results/w10-report.md);
W11 (map-reduce: one extraction call per firm, corrective re-search, one reduce call) with DeepSeek `deepseek-v4-pro`, thinking on, on the same snapshot: **18/30** adjudicated (tier 1: 11/18; real run on 2026-11-20; blind full read by four scorers 19/30, a first scorer that truncated passages 20/30; the second read in review failed Q12). Three outputs were cut at the 64,000-token output cap (Q20, Q21 here; Q27 in hybrid). The same plans with hybrid-norerank on `exp/hybrid`: 22/30 adjudicated (blind 21/30, tier 1 13/18; [report](https://github.com/RENEGADES20/Competitive-Evidence-Engine-EDJ/blob/4d656d8/evals/hybrid-eval/corpus-2026-11-19/deepseek/report.md), merged into `exp/hybrid` as 4d656d8, PR #268). The two scored runs made 219 new DeepSeek calls, about $14.73 (fts run $6.59, hybrid run $7.84, 22 planner calls $0.31; [cost section](docs/results/w11-report.md#cost)). The DeepSeek baseline before map-reduce (#243) scored 15/30: [docs/results/w11-report.md](docs/results/w11-report.md); next steps: [docs/NEXT.md](docs/NEXT.md). The "PASS 7 / FAIL 21" in the 2026-10-20 log is the retrieval
check on snapshot `corpus-2026-10-18`, not a gate score.

**Retrieval.** Postgres full-text search is the default on `main`. A hybrid mode (keyword +
embeddings, local, no external calls) is kept as an optional component on branch
`exp/hybrid` ([how to use it](#hybrid-search-branch-exphybrid)). In a separate comparison run ([#126 report](https://github.com/RENEGADES20/Competitive-Evidence-Engine-EDJ/blob/exp/hybrid/evals/hybrid-eval/corpus-2026-10-29/report.md),
`exp/hybrid` code, which includes a Q29 fix not yet on `main`, so full-text search scores
28/30 there vs. 27/30 on `main`; each mode at its default before tuning), hybrid without
the reranker ties full-text search at 28/30; median search time: hybrid 0.363 s,
full-text 0.342 s. The reranker added nothing on this text (lower passage recall at every
setting tried, 5 to 9 s slower per search), so it is kept in the code but not used. The tech lead keeps hybrid because hand-maintained synonyms scale poorly as the
corpus grows; it will be re-evaluated on a larger corpus with new questions.

The running log is in [docs/PROGRESS.md](docs/PROGRESS.md).

## Quick start

Full steps and "when it breaks": [docs/RUN.md](docs/RUN.md). The database snapshot to load is on the
[corpus-2026-11-19 release](https://github.com/RENEGADES20/Competitive-Evidence-Engine-EDJ/releases/tag/corpus-2026-11-19): `cee-corpus-2026-11-19.zip` (5 MB), or
`cee-corpus-2026-11-19-vectors.zip` (44 MB) for hybrid search.

Windows (PowerShell)

```powershell
py -3.11 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m pip install -e .
if (-not (Test-Path .env)) { Copy-Item .env.example .env }   # keeps an existing .env; mock works offline
# download cee-corpus-2026-11-19.zip from the GitHub release corpus-2026-11-19, unzip the .dump into .\snapshots
powershell -ExecutionPolicy Bypass -File scripts\restore.ps1
.\.venv\Scripts\python.exe -m cee.smoke   # expect PASS
.\.venv\Scripts\python.exe -m streamlit run src\cee\app\streamlit_app.py
```

Mac (Terminal)
```bash
python3.11 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python -m pip install -e .
[ -f .env ] || cp .env.example .env   # keeps an existing .env; mock works offline
# download cee-corpus-2026-11-19.zip from the GitHub release corpus-2026-11-19, unzip the .dump into ./snapshots
bash scripts/restore.sh
.venv/bin/python -m cee.smoke   # expect PASS
.venv/bin/python -m streamlit run src/cee/app/streamlit_app.py
```

Open http://localhost:8501. Real answers need a model key in `.env` (`LLM_PROVIDER=deepseek` and
`DEEPSEEK_API_KEY`); with `LLM_PROVIDER=mock` the app runs offline and quotes passages instead of
writing an answer.

## Hybrid search (branch `exp/hybrid`)

**What it is.** `main` finds passages that use the words of the question (full-text search,
shown as **Exact match**). Hybrid search, shown as **Smart search**, also finds passages that say
the same thing in other words: it adds a small embedding model (`BAAI/bge-small-en-v1.5`, about
70 MB, runs on your computer, no external calls) and merges both result lists. It scored 23/30 on
the bank against 24/30 for full-text search (W12, #272), so it is an option, not the default.
Everything else (the answer flow, filters, citations, demo mode) is the same.

**Which mode you are on.** Look at the sidebar of the Ask page, **Search mode**:
- on `main` the switch is greyed out on Exact match and says Smart search runs on `exp/hybrid`;
- on `exp/hybrid` you can pick either; while the setup below is missing, the switch stays on Exact
  match and says Smart search is not set up;
- every live answer ends with a line "Found with: Exact match" or "Found with: Smart search".

**Turn it on, once.** Three steps, from the repo folder.

1. Switch to the branch, install the vectors extra (`fastembed`, `onnxruntime`; no PyTorch) and get
   the embedding model:
   ```powershell
   git switch exp/hybrid
   .\.venv\Scripts\python.exe -m pip install -r requirements.txt -r requirements-vectors.txt
   .\.venv\Scripts\python.exe -m pip install -e .
   .\.venv\Scripts\python.exe -m cee.retrieve.embed --fetch
   ```
   ```bash
   git switch exp/hybrid
   .venv/bin/python -m pip install -r requirements.txt -r requirements-vectors.txt
   .venv/bin/python -m pip install -e .
   .venv/bin/python -m cee.retrieve.embed --fetch
   ```
2. In `.env` set `CEE_VECTORS=on`. Optional: `RETRIEVAL_MODE=hybrid-norerank` makes Smart search
   the default pick (leave `fts` to start on Exact match).
3. Load the vectors (with `CEE_VECTORS=on` already saved in `.env`: the restore script adds the
   vector table only then). Either restore the snapshot that already holds them,
   `corpus-2026-11-19-vectors.dump` (in `cee-corpus-2026-11-19-vectors.zip` on the
   [corpus-2026-11-19 release](https://github.com/RENEGADES20/Competitive-Evidence-Engine-EDJ/releases/tag/corpus-2026-11-19); unzip it into `snapshots/` first; a few minutes):
   ```powershell
   powershell -ExecutionPolicy Bypass -File scripts\restore.ps1 snapshots\corpus-2026-11-19-vectors.dump
   ```
   ```bash
   bash scripts/restore.sh snapshots/corpus-2026-11-19-vectors.dump
   ```
   or compute them on your computer from the normal snapshot (21,161 passages, roughly 15 to 30
   minutes on a laptop CPU; it can be stopped and run again, and ends with `0 still missing`):
   ```powershell
   .\.venv\Scripts\python.exe -m cee.retrieve.embed --missing
   ```
   ```bash
   .venv/bin/python -m cee.retrieve.embed --missing
   ```

Then start the app as usual and pick **Smart search** in the sidebar. Full detail and "when it
breaks": [docs/RUN.md](docs/RUN.md), "Vectors" and "Run each retrieval mode".

**Go back to `main`.** Run `git switch main`. You can leave `CEE_VECTORS` and `RETRIEVAL_MODE` in
`.env`: `main` ignores them, and the vectors stay in their own table, which `main` never reads.

**The reranker is kept but not used.** The branch also holds a reranker (`hybrid` mode: a second
local model, about 120 MB, that re-orders the passages). The app's Smart search does not use it: on
this corpus it found fewer of the expected passages than plain hybrid and made each search 5 to 9 s
slower (#126). The evaluation script can still run it (`scripts/eval_run.py --mode hybrid`, after
`python -m cee.retrieve.hybrid --fetch`).

## Code map

| Path | What |
|---|---|
| `src/cee/ingest/` | EDGAR fetch, PDF parser, chunking, loading, manifest checks |
| `src/cee/retrieve/fts.py` | Entity resolution and full-text search with SQL hard filters |
| `src/cee/retrieve/hybrid.py`, `modes.py` | Hybrid search (on branch `exp/hybrid` only) |
| `src/cee/retrieve/planner.py` | Question planner: aspects, sub-questions (firms x aspects) |
| `src/cee/answer/` | Per-firm extraction (map), evidence matrix, reduce call, citation and number checks; providers mock / anthropic / openai / deepseek |
| `src/cee/ask.py` | The end-to-end pipeline, logs every query |
| `src/cee/app/` | Web interface: Ask, source view, Coverage, Architecture (`architecture.py` holds the module text) |
| `db/schema.sql`, `docker-compose.yml` | Database |
| `scripts/*.ps1` | `restore`, `build-snapshot`, `ingest` |
| `tests/` | Offline tests (`python -m pytest -q`) |

## Documentation map

| File | What it is for |
|---|---|
| [CLAUDE.md](CLAUDE.md) | Ground rules, architecture invariants, which spec to read, branch rules |
| [PLANS.md](PLANS.md) | ExecPlan template used for every task |
| [docs/BRIEF.md](docs/BRIEF.md) | What we are building, use cases, firms, gates |
| [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) | W11 pipeline, schema, retrieval modes, reference projects |
| [docs/TEAM.md](docs/TEAM.md) | Roles and week-by-week tasks |
| [docs/RUN.md](docs/RUN.md) | Install, daily use, snapshots, troubleshooting, real-model and retrieval-mode runs |
| [docs/results/gate4-report.md](docs/results/gate4-report.md) | Gate 4 results: 30 answers with citations, scores, known gaps |
| [docs/results/w11-report.md](docs/results/w11-report.md) | W11 map-reduce results (fts), cost, comparison with hybrid |
| [docs/NEXT.md](docs/NEXT.md) | What to build next |
| [docs/PROGRESS.md](docs/PROGRESS.md) | Status log and weekly scores |
| [docs/DECISIONS.md](docs/DECISIONS.md) | Architecture decision records (ADRs) |
| [docs/DASHBOARD.md](docs/DASHBOARD.md) | Project board setup, weekly checks, snapshot publishing |
| [specs/](specs/) | One spec per work area |
| [evals/questions.yaml](evals/questions.yaml) | The 30-question bank (append-only) |
| [config/entities.yaml](config/entities.yaml) | Firms, aliases, segments, caveats |
| [data/manifest.csv](data/manifest.csv) | List of every stored document |

## How to contribute

Everyone works through Claude Code:

1. Pick an issue assigned to you on the project board.
2. In Claude Code run `/start-task <issue#>`. It reads the issue and spec, writes an
   ExecPlan with you, and creates your branch.
3. Build and test with Claude Code.
4. Run `/finish-task`. It checks your proof of work, pushes the branch and opens a PR.
5. The tech lead reviews and merges. Nobody pushes to `main`.
