# RAGOpt

RAGOpt benchmarks retrieval pipelines against a fixed document corpus and labeled questions. It runs Optuna trials in the background, compares them with a baseline, and exports the recommended configuration as JSON.

See the [Vercel deployment guide](deploy/vercel/README.md) for a public deployment with on-demand experiments.

## Run locally from Windows CMD

Use Windows CMD for FastAPI and Vite, and Ubuntu under WSL2 for the database, broker, and Celery worker. The setup uses no containers. Install uv and Node.js LTS on Windows before starting.

### 1. Start PostgreSQL and Redis

Install Ubuntu from an administrator CMD if needed.

```cmd
wsl --install -d Ubuntu
```

Open Ubuntu once and finish its Linux account setup. Then run from CMD. If your WSL distribution has a different name, use the name shown by `wsl --list --verbose`.

```cmd
wsl -d Ubuntu -- sudo apt update
wsl -d Ubuntu -- sudo apt install -y postgresql redis-server
wsl -d Ubuntu -- sudo service postgresql start
wsl -d Ubuntu -- sudo service redis-server start
wsl -d Ubuntu -- redis-cli ping
```

Expect `PONG`. On a fresh database setup, create the application role and database.

```cmd
wsl -d Ubuntu -- sudo -u postgres createuser --pwprompt ragopt
wsl -d Ubuntu -- sudo -u postgres createdb --owner=ragopt ragopt
wsl -d Ubuntu -- psql -h 127.0.0.1 -U ragopt -d ragopt -W -c "SELECT current_database(), current_user;"
```

### 2. Run the API with Windows uv

Use your existing `backend\.env` if it already has the PostgreSQL password. On a fresh checkout, copy the example and replace the placeholder password. Redis defaults to the local WSL service. Leave the Qdrant URL empty for in-process vector search.

```cmd
cd /d D:\projects\RAGOpt\backend
if not exist .env copy .env.example .env
notepad .env
set PYTHONDONTWRITEBYTECODE=1
uv sync --locked
uv run --env-file .env python -m alembic upgrade head
uv run --env-file .env uvicorn app.main:app --reload
```

Check `http://127.0.0.1:8000/api/health/db` for `{"status":"ok"}`. Open `http://127.0.0.1:8000/docs` for the API.

### 3. Start the worker from a second CMD window

Enter Ubuntu from CMD. Install Linux uv if it is absent. The WSL virtual environment lives under your Linux home so it stays separate from the Windows one.

```cmd
wsl -d Ubuntu
```

Run the remaining commands inside that Ubuntu shell.

```bash
curl -LsSf https://astral.sh/uv/install.sh | sh
export PATH="$HOME/.local/bin:$PATH"
cd /mnt/d/projects/RAGOpt/backend
export UV_PROJECT_ENVIRONMENT="$HOME/.venvs/ragopt"
export PYTHONDONTWRITEBYTECODE=1
uv sync --locked
uv run --env-file .env celery -A app.worker:celery_app worker --loglevel=INFO --concurrency=1
```

Keep the worker window open. If an experiment stays queued, confirm the worker has started and both processes use the same Redis URL. Celery runs in Ubuntu because it has no official native Windows support.

### 4. Run the frontend from a third CMD window

```cmd
cd /d D:\projects\RAGOpt\frontend
npm ci
npm run dev
```

Open the local URL Vite prints and choose **Create account**. Sign-up and sign-in open your workspace at `/app`. **Datasets** handles file uploads, evidence labels, and version publication. **Experiments** submits jobs, shows trial results, and exports the recommendation. **Search** inspects the baseline on your uploaded documents.

After an upgrade, documents, datasets, and runs created before accounts are preserved in PostgreSQL. To make them visible in a specific account, create the account first. Then run this once as the local database operator from CMD, replacing the example email with the account that should own the old workspace.

```cmd
cd /d D:\projects\RAGOpt\backend
uv run --env-file .env python -B -m app.claim_workspace you@example.com
```

Refresh the workspace after assigning it. For HTTPS deployments, set `RAGOPT_SECURE_COOKIES=1` in the backend environment and keep the frontend and API on the same origin.

### Optional Qdrant server

In-process Qdrant works on small corpora. For server-backed trials, download the appropriate Linux archive from [Qdrant releases](https://github.com/qdrant/qdrant/releases), extract it in Ubuntu, and run the binary from its own writable directory.

```bash
QDRANT__SERVICE__HOST=127.0.0.1 ./qdrant
```

Set `RAGOPT_QDRANT_URL=http://127.0.0.1:6333` in `backend/.env` and restart the API and worker. Each evaluation creates a temporary collection and removes it after use. If the related process is terminated abruptly, a collection may remain on the server.

## Try an experiment

1. In **Datasets**, upload a TXT file containing `The library closes at 6 PM on Fridays.` and another file with unrelated information.
2. Select both files and create a dataset. Add the question “What time does the library close on Fridays?” with the exact sentence as its evidence and “6 PM” as its reference answer.
3. Publish the version. In **Experiments**, pick it and run a budget of four trials with K set to 1. FastEmbed downloads each embedding model the first time that model is used.
4. Open a completed trial to inspect the retrieved passages and annotated evidence. Compare it with the baseline and download **Export JSON**.

TXT, Markdown, and PDFs with selectable text are supported. For newly uploaded PDFs, RAGOpt extracts detected tables one row at a time and records the page for each row and passage. Pages without detected tables use plain-text extraction.

In **Datasets**, choose an evidence document and click **Select evidence**. Find a phrase or browse the extracted passages. Add a row or highlight a shorter passage before adding it. Select each supporting passage separately when the evidence is spread across the document. Selected passages refer to exact positions in the indexed text, so they can identify one occurrence of a repeated phrase. You can also type an exact quote, which must resolve to a unique passage.

Re-upload a PDF to use the new table extraction. Existing documents still open in the picker with their saved text, and published versions keep their original evidence and scores.

For several questions at once, select a dataset and open **Import questions from JSON**. Use document IDs from the upload response. The file can be an array of entries like this:

```json
[
  {
    "question": "What time does the library close on Fridays?",
    "reference_answer": "6 PM",
    "evidence": [
      {
        "document_id": "9ec87dd3-2ebc-49fd-a39f-0dd2b19d5a57",
        "quote": "The library closes at 6 PM on Fridays."
      }
    ]
  }
]
```

## How to read the results

- **Recall@K** is the fraction of labeled spans fully contained in a top-K passage from the right document. One span counts once, even if it appears in multiple overlapping chunks.
- **MRR@K** averages the inverse rank of the first relevant passage, assigning zero to a miss.
- **nDCG@K** discounts each distinct span by the rank of its first matching passage and normalizes by the ideal of recovering all labeled spans at rank one.
- **p95 latency** measures retrieval per query with the diagnostic candidate depth, excluding the corpus index build. Indexing time is recorded separately. An hourly compute rate enables a per-trial estimate based on indexing and retrieval time.
- **Failure details** distinguish results below K, evidence that was missed in the diagnostic candidate set, and evidence that could not fit inside an indexed chunk.
- **Recommendations** follow the selected Optuna objective and any latency or cost limit. Trial 0 is the fixed dense baseline and counts toward the trial budget. Optional holdout questions are selected from the frozen version by the experiment seed and excluded from tuning.
- **Export** contains the chosen pipeline, dataset fingerprint, K, seed, experiment options, and metrics. Pass the exported `config` and its K to `POST /api/evaluations/retrieval/batch` to rerun batch retrieval. Set `question_ids` to the exported tuning or holdout IDs to replay that split.

On the same dataset version, Optuna varies fixed-window or paragraph-aware chunking, overlap, two FastEmbed models, BM25+ or dense or hybrid retrieval, and optional term-coverage or cross-encoder reranking. Hybrid uses reciprocal rank fusion. Qdrant is the vector backend.

Choose **Controlled comparison** to test two embedding models with the same retrieval settings. Every chunk size and overlap combination gets a matched pair of trials. Set a range's minimum and maximum to the same value to hold it fixed. If you use a holdout, the recommended model and its paired counterpart are evaluated with the same chunk settings.

### Compare finalist answers

Finish an experiment with a nonzero holdout and open **Evaluate finalist answers**. Select two or three completed trials, review the number of evaluations, and start the batch. Each trial uses the same frozen holdout questions, the experiment's top K, and the same configured answer model. The generator sees the question and retrieved passages. Grading compares the resulting answer and citations with the frozen reference answer and evidence.

The saved report shows token F1, evidence citation accuracy, unsupported answers, grading coverage, p95 retrieval and generation time, and estimated generation cost for graded answers. Open a question to read the answers and inspect cited passages. Token F1 measures lexical overlap. Generation cost is shown when both token prices and usage are available.

Run `uv run --env-file .env alembic upgrade head` from `backend` before using this feature, and restart the API and local Celery worker. Set `OPENAI_API_KEY` in the server environment. Hosted batches use Vercel Workflows and share the demo's daily answer quota.

For a controlled reranker comparison, run at least six trials. Trial 4 runs hybrid search with a pool of up to 60 candidates, and Trial 5 uses the same settings plus the `Xenova/ms-marco-MiniLM-L-6-v2` cross-encoder. Compare the same questions and inspect their ranks, mean nDCG, and p95 query latency. The cross-encoder downloads on first use and runs on the worker's CPU. Its per-query inference is included in p95 latency.

## Try the recommended pipeline on new questions

Open a completed run and expand **Test recommendation**. Ask a new question to retrieve the ranked passages from the run's published documents. Keep **Generate an answer** selected to get a sourced answer when the answer provider is configured. The passages remain available if generation is unavailable.

The signed-in endpoint is `POST /api/experiments/{experiment_id}/ask`. Send a JSON body such as `{"question":"When does the library close on Friday?","generate_answer":false}` for retrieval only. The server loads the saved recommendation and rebuilds its index on each request.

For questions that require facts from several sections, enable **Split compound questions before searching** or send `"decompose":true` in the API request. The configured answer provider turns the question into focused searches. RAGOpt builds the index once, runs those searches alongside the original question, and interleaves distinct passages for the final answer. The combined passage limit is at least the number of searches. The playground shows the searches used.

## Optional answers and Ragas

Set `OPENAI_API_KEY` in `backend/.env` and restart the Windows API with `uv run --extra answers --env-file .env uvicorn app.main:app --reload`. The trial detail view can generate an answer with numbered citations and score it against the frozen reference. Select **Use Ragas judge** for factual correctness scoring. Generation sends the question and retrieved text to the configured OpenAI model, and the judge compares the answer with its reference. A configured input/output price per million tokens enables a generation-cost estimate. Judge calls are outside that estimate.

The answer endpoint also accepts a supplied answer and character-offset citations from another system. It can score token overlap and citations locally without provider credentials. Hosted answer scores are returned on demand. Retrieval experiments and results are stored in PostgreSQL.

## Code map

| Area | Entry point |
|---|---|
| Uploads, datasets, and single-question evaluation | `backend/app/main.py` |
| Dashboard, trial details, and export API | `backend/app/dashboard.py` |
| Chunking, embeddings, BM25, Qdrant, and reranking | `backend/app/retrieval.py` |
| Evidence matching and retrieval metrics | `backend/app/evaluation.py` |
| Trial selection and recommendation | `backend/app/experiments.py` |
| Celery task | `backend/app/worker.py` |
| Hosted and external answer scoring | `backend/app/answers.py` |
| Dashboard | `frontend/src/App.tsx` |

The browser workflow above doubles as a manual smoke test. The frontend build is `npm run build`, and the database schema check is `uv run --env-file .env python -m alembic check` after upgrading the migration.

Licensed under Apache-2.0.
