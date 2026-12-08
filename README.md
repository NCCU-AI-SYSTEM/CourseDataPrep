# CourseDataPrep

Turns the crawler's SQLite database into a PostgreSQL artifact — one
`data.sql.gz` plus the `contract.yaml` that describes it.

This repo carries its own PostgreSQL (`docker compose`, port **5433**). Raw
course data and every intermediate state stay here; only the finished artifact
leaves.

Run once per semester, by whoever maintains the data. If you already have an
artifact and just want to run the application, you do not need this repo.

## Requirements

- `python >= 3.13` and [`uv`](https://github.com/astral-sh/uv)
- Docker
- A SQLite database from the crawler ([NCCUCourse](https://github.com/NCCUCourseScheduling/NCCUCourse)), not in git
- An Ollama server at `models.yaml`'s `base_url` with its two models, unless the
  build runs with `--llm off --skip-aspects` (see [models.yaml](#modelsyaml))

## One command

```sh
docker compose up -d postgres
uv sync
uv run python -m prep.release build --source <crawler>.db            # build and check
uv run python -m prep.release build --source <crawler>.db --promote  # ... and make it current
uv run python -m prep.release build --source <crawler>.db --llm off --skip-aspects   # no LLM calls
uv run python -m prep.release build --from load_struct               # resume the last .partial
uv run python -m prep.release list | promote <name> | rollback
```

It runs every step below in order, for the semester in `contract.yaml`, and
writes one folder per build:

```
releases/
  115-1_20261102-0300/
    data.sql.gz        the artifact (schemas public and course_struct)
    contract.yaml      copy of this repo's, ships with it
    manifest.json      sha256 of each file and of the source, row counts, commits, step times,
                       struct_code_source, models.yaml, embedding device and precision
    prepare_report.md  the coverage gate, the diff against the live build, PostgreSQL counts
    report.json        coverage per field and consistency checks (prep.struct.verify_structured)
    course_struct.db   the structured data as SQLite, for scheduling_test's offline evaluation
    logs/
  current  -> 115-1_20261102-0300
  previous -> 115-1_20261101-0300
```

A step that fails stops the build in `<name>.partial/`; nothing becomes `current`
until every step, including `prep.check`, has passed.

`--llm` is `on` by default. With `off` the structured extraction reads only its cache
(`data/struct/structured_cache/`), which holds answers for syllabi already seen; a new
semester's syllabi are not in it, so grading and weekly coverage fall under the 90% gate
(115-1: 89.9% and 87.6% with `off`, 98.3% and 98.2% after the LLM pass) and the build stops.
`off` is for rebuilding a semester whose answers are cached. `--llm` covers the structured
extraction only; the review aspects call `models.yaml`'s `aspects` model unless
`--skip-aspects` is given, and the report says when a build has no review aspects.

The sections below are the same steps by hand.

---

# Steps

## 1. Start the database

```sh
docker compose up -d postgres
```

## 2. Load the crawler's SQLite

The crawler produces SQLite; everything after this is PostgreSQL. pgloader moves
the rows straight into the database from step 1:

```sh
LOAD_SQLITE=<crawler>.db docker compose --profile load run --rm pgloader
#           table name     errors       rows
#  ---------------------  ---------  ---------
#          public.course          0       3650
#            public.rate          0     232652
#          public.result          0       1308
#         public.teacher          0         11
```

Then narrow the integers. SQLite has no integer width, so pgloader maps every
INTEGER to `bigint`:

```sh
docker compose exec postgres psql -U postgres -d academic -c "
DO \$\$
DECLARE r RECORD;
BEGIN
    -- The join to information_schema.tables is load-bearing: columns lists views
    -- too, and an image that ships pg_stat_statements puts pg_stat_statements_info
    -- in public with a bigint column. ALTER COLUMN on a view is a hard error.
    FOR r IN (SELECT c.table_name, c.column_name
              FROM information_schema.columns c
              JOIN information_schema.tables t
                ON t.table_schema = c.table_schema AND t.table_name = c.table_name
              WHERE c.table_schema = 'public'
                AND c.data_type = 'bigint'
                AND t.table_type = 'BASE TABLE')
    LOOP
        EXECUTE format('ALTER TABLE %I ALTER COLUMN %I TYPE integer', r.table_name, r.column_name);
    END LOOP;
END;
\$\$;"
```

Run this immediately after pgloader.

Check:

```sh
docker compose exec postgres psql -U postgres -d academic \
  -c "SELECT y, s, COUNT(*) FROM course GROUP BY y,s ORDER BY y DESC LIMIT 3;"
#   y  | s | count
#  115 | 1 |  3650     <- the semester contract.yaml names
```

pgloader also folds `COURSE` to `public.course`, which is what everything
downstream queries, and recreates the primary key from the SQLite schema.

> [!IMPORTANT]
> pgloader **creates** tables, so clear the old ones before reloading:
> ```sh
> docker compose exec postgres psql -U postgres -d academic \
>   -c "DROP SCHEMA public CASCADE; CREATE SCHEMA public;"
> ```
> `CASCADE` also drops the `vector` and `pg_search` extensions, since they live
> in `public` — the `drop cascades to extension ...` lines are expected, and
> step 4 recreates them.
>
> pgloader logs constraint failures and **exits 0 regardless**. A NULL in a
> primary-key column, for one, makes the whole PRIMARY KEY disappear. If the
> output contains `ERROR`, do not continue.

## 3. Install

```sh
uv sync
```

`DATABASE_URL` needs no setting; it defaults to this repo's own database
(`postgresql://postgres:postgres@localhost:5433/academic`).

## 4. Apply the schema

Renames the crawler's `time` column to `time_raw`, indexes the semester, creates the
`vector` and `pg_search` extensions and records the contract in `schema_meta`:

```sh
uv run python -m prep.migrate
# [migrate] applying 02-extensions.sql ...
# [migrate] applying 03-course.sql ...
# [migrate] done. schema_meta:
#            schema_version = 10
#            embed_model = intfloat/multilingual-e5-large-instruct
#            ...
```

Idempotent. `public.course` keeps the crawler's columns; the app reads course details and
schedules from it.

## 5. Build the course search data — the GPU step

`prep.struct.gate` builds `course_struct.db` for the same semester (structured fields,
sessions, assessment, review aspects, e5 vectors) and exits 1 when its quality gate
fails:

```sh
uv run python -m prep.struct.gate --semester 115-1 --src <crawler>.db --out-dir out/struct_115-1 \
    [--llm off] [--skip-aspects] [--live releases/current/course_struct.db]
```

The gate: every field with at least 50 applicable courses reaches 90% extraction
coverage; every syllabus field has raw text for at least 80% of courses; no stable
table (`eval_item`, `weekly`, `restriction`, `session`, `aspect`, `embedding`) drops
below half of the current release's rows. See [prep.struct](#prepstruct) for what each step does.

The device (`prep.device`) is `EMBED_DEVICE=auto` by default: `cuda` when torch
sees CUDA and `torch.cuda.mem_get_info()` reports at least 4 GB free, otherwise
`cpu`. A GPU another job has filled is visible but would run out of memory, so
availability alone is not enough. `EMBED_DEVICE=cuda` or `cpu` forces the choice;
Apple's `mps` is not used. `prep.release` resolves the device once per run and records it
in the manifest with the precision: the document encoder loads e5 in float16 on `cuda`
and float32 on `cpu`. The two precisions differ in the last digits, which can swap
near-ties in a ranking.

torch is deliberately **not** pinned to the CPU wheel index (see
`pyproject.toml`), so Linux and Windows with NVIDIA get the CUDA build.

## 6. Load it

```sh
uv run python -m prep.load_struct --db out/struct_115-1/course_struct.db
```

The file is refused when its semester, embedding model or dimension disagree with
`contract.yaml`. The load replaces the `course_struct` schema in one transaction and
leaves `public` alone. `prep.release` runs step 5 first, before it touches the database.

## 7. Build the artifact

Check first. Two things block shipping — `schema_meta` disagreeing with
`contract.yaml`, and a `course_struct` schema that is missing, from another semester or
without its BM25 index or vectors — and both fail silently downstream:

```sh
uv run python -m prep.check
# [check] passed 115-1: <courses> courses, <searchable> searchable.
```

It also runs three SQL smoke queries on `course_struct`, one per kind of search: a topic
(`統計` on the char n-gram bm25 index), a time condition (Wednesday 13–18) and a named
course through a trusted alias (`個經`). Each must return courses. The full search
smoke needs the query side and runs in CourseLangChain after it loads the release.

Then dump. `pg_dump` runs inside the container, since a development machine
usually has no postgres client; `gzip` runs here. `pipefail` makes a failed
`pg_dump` fail the whole pipe instead of leaving a truncated `data.sql.gz`:

```sh
set -o pipefail
docker compose exec -T postgres pg_dump -U postgres -d academic \
  -Fp --no-owner --no-privileges -n public -n course_struct \
  | sed 's/^CREATE SCHEMA public;$/CREATE SCHEMA IF NOT EXISTS public;/' | gzip > data.sql.gz
```

`-T` matters: without it compose allocates a TTY and corrupts the pipe.

`-n public -n course_struct` matters too: the ParadeDB image creates the `paradedb`, `tiger` and
`topology` schemas (pg_search, PostGIS) in every new database, so a full dump restored
into a fresh container stops at `schema "paradedb" already exists`. The extensions the
data needs, `vector` and `pg_search`, come with the image. Naming `public` with `-n` makes pg_dump create
it, which every new database already has; the `sed` turns that into `IF NOT EXISTS`.

The format is `-Fp … | gzip`, not `-Fc`: the postgres entrypoint restores
`*.sql` and `*.sql.gz` on first start but ignores `.dump`, so plain SQL needs no
restore script on the consuming side. Both formats measured the same size with
byte-identical data.

Two dumps of one database are not byte-identical — PG18 writes a random token
into the `\restrict` line — but the data is.

## 8. Ship it

Two files make up a release:

```
data.sql.gz      the data
contract.yaml    what the data is — which semester, which embedding model
```

The filename carries no semester because `contract.yaml` already states it, and
the two only mean anything together.

Copy **both** to whoever consumes them. The artifact is restored by the
postgres entrypoint; `contract.yaml` is copied as-is, not edited on the other
side — see below.

Raw course data stays here. It has no place in a runtime repo.

---

## contract.yaml

Describes what the artifact contains: schema version, embedding model,
dimension, and semester. `prep.migrate` writes these values into the database's
`schema_meta` table, and they travel inside the artifact.

The consumer keeps a copy of this file and compares it against `schema_meta` at
startup, refusing to serve on a mismatch. That is why it ships **as a copy**
rather than being maintained separately in two places — a comparison someone has
to remember to run is not a safeguard.

What this prevents: re-embedding here with a different model while the consumer
still expects the old one. Query vectors and stored vectors then come from
different models, and **retrieval does not fail — it quietly returns
semantically unrelated courses**, which is the hardest kind of bug to notice.

To change the contract: edit it here, build a new release and ship the file alongside it.

## models.yaml

The LLMs data preparation calls, read by `prep.release` and every `prep.struct` step.
Embedding models are data properties and stay in `contract.yaml`.

```yaml
endpoint: ollama                 # only ollama (/api/chat) for now
base_url: http://localhost:11434
structured: gemma4:31b-cloud     # fields the rules miss: grading, weekly, notes, prerequisites
aspects: gemma4:12b              # review aspects
```

The manifest records the file as used. The structured cache key hashes the job,
the prompt version, the model and the input, so switching `structured` asks the new
model for everything it has not answered yet.

## prep.struct

Structured data preparation, moved from scheduling_test v5.0（2dd2834）. The query side
(planner, search pipeline, `src/v5`) stayed there and is ported to CourseLangChain on
its own; the two sides meet only in the `course_struct` schema.

| Step | Module | Reads | Writes |
|---|---|---|---|
| aspects | `prep.struct.extract_aspects` | past reviews in the crawler DB, `models.yaml` aspects | `ASPECTS_DIR/<model>.jsonl` (default `out/aspects/<semester>`), resumes per course family |
| structure | `prep.struct.build_structured` | crawler DB, `data/struct/structured_cache/`, `data/struct/unit.json` | `course_struct.db` |
| runtime | `prep.struct.build_runtime` | `course_struct.db`, aspects, `data/struct/nccu_units.tsv` | `dept`, `unit`, `aspect`, `embedding`, `search_doc`, `search_session` |
| verify | `prep.struct.verify_structured` | both DBs | `report.json` (coverage, consistency checks) |
| gate | `prep.struct.gate` | the above | runs them in order, `prepare_report.md`, exit 0 / 1 / 2 |

Each step is its own process with `STRUCT_SEMESTER` and `STRUCT_SOURCE_DB` set, because
several modules read those at import time.

Review aspects are tied to the crawler DB they came from (which reviews link to which
course); do not mix files built from different source databases. Without an aspects
file the build keeps the syllabus-derived aspects only and logs a warning.

`data/struct/structured_cache/` is in git so that a semester can be rebuilt without LLM
calls. It came from scheduling_test v5.0, whose key had no model; every row there
recorded its model (all `gemma4:31b-cloud`), so the rows were re-keyed by recomputing
the inputs from the 114-2 and 115-1 syllabi: 1,880 of 1,920 rows. The other 40 come
from older rule versions whose inputs no longer occur; they are kept with
`"legacy_key": true` and are never returned.

Differences from scheduling_test v5.0, by decision:

- No jieba-initial aliases (`source = rule`). The search never trusted them and
  aliases come from reviews and seeds only. Two prerequisite abbreviations depended on
  them (115-1 `臨床心理學概論` 心測, 114-2 `策略管理` 成管會) and are seeds now. Compared with
  v5.0's build with `--llm off`, every table is identical except the provenance: the
  prereq `method` label of those two (`alias:rule` → `alias:seed`) and the two seed rows
  in `alias`.
- No precision samples or alias evaluation in the report; both were 114-2 measurements.
- No search smoke in the gate; `prep.check` runs SQL smoke queries instead.
- No crawl, staging, promote or archive; `prep.release` keeps releases.

## What each module does

| Module | Purpose |
|---|---|
| `prep.migrate` | Applies `init-scripts/02~03` and creates `schema_meta`. |
| `prep.load_struct` | `course_struct.db` → the `course_struct` schema, refused when its semester, embedding model or dimension disagree with `contract.yaml`. |
| `prep.struct.*` | Builds `course_struct.db`; see [prep.struct](#prepstruct). |
| `prep.device` | Picks the embedding device (`EMBED_DEVICE` auto / cuda / cpu); `choose_device` is a pure function. |
| `prep.check` | Blocks shipping on a contract mismatch, an unfit `course_struct` schema or a failed smoke query. Building the artifact is one shell pipe, so it stays in the README. |

## Troubleshooting

### Embedding model fails to download (401 / GatedRepoError)

`contract.yaml` names a gated model, which requires access approval on
HuggingFace. Set `HF_TOKEN`.

### `could not resize shared memory segment`

Docker gives `/dev/shm` only 64MB by default. This repo's compose sets
`shm_size: 1gb`; add it if you start the container some other way.

### Dimension mismatch

`<model> gives X dimensions, contract.yaml says Y`. Changing the model means changing
`embed_model` and `embed_dim` together, adding an encoder spec in `prep.struct.encoder`,
and building a new release.
