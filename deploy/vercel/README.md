# RAGOpt on Vercel

The public deployment uses two Vercel projects from this repository. Visitors open the frontend project. It serves the Vite build and forwards browser API requests to the FastAPI project on the server, preserving the app's session cookie and origin checks. The hosted backend starts an on-demand workflow. The local backend continues to use Celery and Redis.

## Set up cloud resources

1. Provision a fresh PostgreSQL database, for example by adding the Neon free integration to the backend Vercel project. Keep the local database separate from the public deployment.
2. Create a **private** Vercel Blob store in the frontend project. Save its private hostname, which ends with `.private.blob.vercel-storage.com`. Use the store's read-write token in both projects. The frontend issues short-lived tokens that can upload only one PDF to the signed-in account's path. FastAPI extracts the text and stores it in PostgreSQL.
3. Use one strong random `RAGOPT_WORKFLOW_SECRET` in both projects. It authenticates calls between the two deployments.

## Backend project

Set the root directory to `backend` and the framework to FastAPI. Set these variables in the production environment.

| Variable | Value |
|---|---|
| `RAGOPT_HOSTED` | `1` |
| `RAGOPT_PUBLIC_ORIGIN` | The frontend HTTPS origin, with no path |
| `RAGOPT_WORKFLOW_SECRET` | Shared secret |
| `DATABASE_URL` | PostgreSQL URL from the Neon integration, or set `RAGOPT_DATABASE_URL` for another provider |
| `RAGOPT_SECURE_COOKIES` | `1` |
| `HF_HOME` | `/tmp/ragopt-huggingface` |
| `FASTEMBED_CACHE_PATH` | `/tmp/ragopt-fastembed` |
| `RAGOPT_BLOB_HOST`, `BLOB_READ_WRITE_TOKEN` | Private Blob hostname and token |
| `RESEND_API_KEY` | Resend sending key, stored as a production secret |
| `RAGOPT_EMAIL_FROM` | Sender address on your verified Resend domain |
| `RAGOPT_EMAIL_CODE_SECRET` | Random secret of at least 32 characters, stored as a production secret |
| `OPENAI_API_KEY` | Optional. Enables generated answers and decomposition. |

Vercel Functions can write to `/tmp`. The cache paths let FastEmbed download embedding and reranking models and reuse them on warm instances.

Signup sends an eight-digit code before creating an account. Existing users enter their current password and verify their email when they next sign in. Configure Resend and confirm delivery to a test mailbox before promoting this release. Existing workspaces are kept. For local development, set the same three email variables in the backend environment and apply the migration.

Before exposing the API, apply migrations against the hosted database. From `backend`, set `RAGOPT_DATABASE_URL` to the direct connection URL in `.env.hosted`, then run:

```sh
uv sync --locked --no-dev
uv run --no-sync --env-file .env.hosted python -m alembic upgrade head
```

Deploy this project and record its stable HTTPS origin. The answer generation SDK is included by default. Optional Ragas evaluation also requires installation with the `answers` extra.

## Frontend project

Set the root directory to `frontend` and select Next.js. For production, set `RAGOPT_BACKEND_URL` to the API HTTPS origin and `RAGOPT_PUBLIC_ORIGIN` to the frontend HTTPS origin. Also set the same `RAGOPT_WORKFLOW_SECRET` and attach the private Blob store. The build uses `npm run build:hosted`.

Every hosted experiment persists one trial per workflow step. Public limits include eight trials per run, twenty evaluation questions, and a corpus of up to 100,000 extracted characters. Daily account and deployment counters bound uploads, retrieval, experiments, and answer requests. The deployment can use in-process Qdrant for a small demo.

## Verify before sharing

1. Open the public site, create an account using a mailbox you control, and verify the emailed code. Refresh `/app` to verify the session.
2. Upload a PDF and check evidence matching. Use a PDF larger than 4.5 MB to verify direct Blob uploads as well.
3. In **Datasets**, choose **Load sample dataset**. Run a six-trial optimization and reload during the run. Check that each trial has metrics and that the hybrid comparison shows results with and without the cross-encoder.
4. Compare evidence, export JSON, and ask a new question in **Test recommendation**. With the answer provider configured, verify the citations link to the retrieved passages.
5. Sign in with a second account and check that it has its own workspace.
