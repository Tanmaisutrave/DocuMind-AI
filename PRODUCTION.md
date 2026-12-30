# DocuSense AI — Production Configuration Guide

This guide covers environment configuration, MongoDB Atlas setup, storage persistence, security controls, and startup/operations for running **DocuSense AI** in production.

## 1. Backend Environment (`backend/.env`)

Never commit `backend/.env` or real secrets to source control. Start from `backend/.env.example` and configure:

| Variable | Production Requirement | Notes |
|---|---|---|
| `ENVIRONMENT` | `production` | Enables strict config validation and `Secure` auth/CSRF cookies |
| `DEBUG` | `false` | Required (`ENVIRONMENT=production` rejects `DEBUG=true`) |
| `API_V1_PREFIX` | `/api/v1` | Versioned API prefix |
| `SECRET_KEY` | Random >= 32 chars | Generate via `python -c "import secrets; print(secrets.token_urlsafe(48))"` |
| `ALGORITHM` | `HS256` | JWT signing algorithm |
| `ACCESS_TOKEN_EXPIRE_MINUTES` | `60` (or shorter) | JWT lifetime; logout revokes `jti` immediately in `revoked_tokens` |
| `MONGODB_URI` | `mongodb+srv://...` or `mongodb://...` | Required when `ENVIRONMENT=production`; must not contain placeholder values |
| `MONGODB_DB_NAME` | `documind_ai` | Application database name |
| `MONGODB_CONNECT_TIMEOUT_MS` | `5000` | Client connection timeout (ms) |
| `MONGODB_SERVER_SELECTION_TIMEOUT_MS` | `5000` | Server selection timeout (ms) |
| `GEMINI_API_KEY` | Valid Google AI key | Kept strictly server-side |
| `GEMINI_CHAT_MODEL` | `gemini-3.8-flash` | Configurable supported Gemini chat model |
| `GEMINI_EMBEDDING_MODEL` | `gemini-embedding-001` | Must remain consistent across existing FAISS vector indexes |
| `FRONTEND_URL` | `https://app.example.com` | Exact HTTPS origin allowed by credentialed CORS |
| `UPLOAD_DIR` | `storage/uploads` | Persistent non-temp directory for uploaded PDF files |
| `FAISS_DIR` | `storage/faiss` | Persistent per-user FAISS index storage |
| `MAX_UPLOAD_SIZE_MB` | `25` | Enforced via streaming chunk counter |

> **Local `.env` Cleanup Note:** Remove any obsolete `DATABASE_URL` or `SQL_ECHO` entries from existing `.env` files after cutting over to MongoDB-only builds.

## 2. MongoDB Atlas Setup & Indexes

1. Provision a MongoDB 8.x compatible cluster on MongoDB Atlas (or self-managed replica set).
2. Create a dedicated database user with least-privilege `readWrite` permissions scoped strictly to `documind_ai` (avoid cluster-wide admin roles for app runtime).
3. Configure Atlas IP Access List / Private Endpoint so only your backend host(s) can reach the cluster.
4. Set `MONGODB_URI` and `MONGODB_DB_NAME=documind_ai` in `backend/.env` without committing them.
5. FastAPI automatically runs idempotent `ensure_indexes(database)` on startup via its lifespan manager (and retries on `/ready` or `/api/v1/health/ready` if Atlas was temporarily unreachable at boot):
   - `users` (`uq_users_email`)
   - `revoked_tokens` (`uq_revoked_tokens_jti`, TTL `ttl_revoked_tokens_expires_at`, `ix_revoked_tokens_user_id`)
   - `documents`, `document_pages`, `document_chunks`, `counters`
   - `document_summaries`, `document_insights`, `suggested_questions`
   - `chat_sessions`, `chat_messages`

## 3. Health & Readiness Endpoints

- **`GET /health` & `GET /api/v1/health`**: Lightweight liveness endpoints returning service metadata, Gemini config flags, and MongoDB status snapshot without requiring a DB round-trip (`?probe_db=true` runs a bounded MongoDB `ping`).
- **`GET /ready` & `GET /api/v1/health/ready`**: Readiness probes returning HTTP `200` (`status="ready"`) **only** when MongoDB Atlas responds to `ping` AND all required indexes are initialized; otherwise HTTP `503` (`status="not_ready"`).

## 4. Persistent Storage & Multi-Worker Constraints

- Mount persistent non-ephemeral volumes at `UPLOAD_DIR` (`storage/uploads`) and `FAISS_DIR` (`storage/faiss`).
- **Single-Worker Requirement for Local FAISS:** FAISS indexes reside per user on local disk and are coordinated by per-owner in-process `RLock` synchronization. Run Uvicorn with `--workers 1` against a local FAISS volume.

## 5. Authentication & Cookie Security

- Authentication issues `HttpOnly`, `SameSite=Lax`, `Secure=true` (when `ENVIRONMENT=production`) session cookies alongside a readable CSRF token cookie checked against `X-CSRF-Token` on `POST`, `PUT`, `PATCH`, and `DELETE` requests.
- Serve frontend and backend behind HTTPS on the same site (or reverse-proxy `/api` to FastAPI) so `Secure` cookies operate properly.

## 6. Backend & Frontend Startup

### Backend (FastAPI + Uvicorn)
```powershell
cd backend
.\.venv\Scripts\uvicorn.exe app.main:app --host 0.0.0.0 --port 8000 --workers 1
```

### Frontend (Vite Production Build)
Configure `frontend/.env` with `VITE_API_BASE_URL=/api/v1` (or your HTTPS API origin):
```powershell
cd frontend
npm ci
npm run build
```
Serve `frontend/dist/` via Nginx, Caddy, or a CDN, proxying `/api/` to FastAPI.

## 7. Backup & Restore

- **MongoDB Atlas:** Enable Atlas Continuous Cloud Backup or scheduled snapshots, or export cleanly via `mongodump --uri="<MONGODB_URI>" --db=documind_ai --out=./backups/mongo_YYYYMMDD`.
- **PDF & FAISS Volumes:** Snapshot/archive `backend/storage/uploads/` and `backend/storage/faiss/` on the **same maintenance window** as `mongodump` so `documents`, `document_chunks.faiss_id`, `counters`, and `.faiss` files stay synchronized.
- **Restore:** Restore storage volumes first, restore MongoDB (`mongorestore`), start FastAPI, and verify `GET /ready` returns HTTP `200`.

## 8. Troubleshooting

- **`/ready` returns `503`:** Check Atlas network allowlist, TLS DNS (`dnspython`), and credentials in `MONGODB_URI`.
- **Gemini `429` or `503` (`chat_rate_limited` / `chat_auth_failed`):** Verify `GEMINI_API_KEY` quota and billing status in Google AI Studio; transient `429` responses retry automatically with exponential backoff.
- **Index dimension or model mismatch:** Keep `GEMINI_EMBEDDING_MODEL` consistent with already-indexed FAISS metadata (`index_meta.json`); changing embedding models requires re-indexing uploaded PDFs with `force_reindex=true`.
