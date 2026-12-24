# DocuMind AI — Production Configuration Guide

This guide covers the required environment configuration, security settings, database migrations, and startup commands for running **DocuMind AI** in production.

## 1. Backend Environment (`backend/.env`)

Never commit `backend/.env` or secrets to source control. Use `backend/.env.example` as a template and configure:

| Variable | Production Requirement | Notes |
|---|---|---|
| `ENVIRONMENT` | `production` | Enables strict config validation and `Secure` cookies |
| `DEBUG` | `false` | Required (`ENVIRONMENT=production` rejects `DEBUG=true`) |
| `SQL_ECHO` | `false` | Prevents logging SQL parameters or private document text |
| `SECRET_KEY` | Random >= 32 chars | Generate via `python -c "import secrets; print(secrets.token_urlsafe(48))"` |
| `ALGORITHM` | `HS256` | JWT signing algorithm |
| `ACCESS_TOKEN_EXPIRE_MINUTES` | `60` (or shorter) | Stateless JWT lifetime; logout revokes `jti` in `revoked_tokens` |
| `DATABASE_URL` | `mysql+pymysql://...` | Must point to MySQL 8.0+ (SQLite is blocked in production) |
| `GEMINI_API_KEY` | Valid Google AI key | Kept strictly server-side |
| `GEMINI_CHAT_MODEL` | `gemini-3.6-flash` | Configurable supported Gemini chat model |
| `GEMINI_EMBEDDING_MODEL` | `gemini-embedding-001` | Must remain consistent with existing FAISS indexes |
| `FRONTEND_URL` | `https://app.example.com` | Exact HTTPS origin allowed by credentialed CORS |
| `UPLOAD_DIR` | `storage/uploads` | Persistent non-temp directory for PDF files |
| `FAISS_DIR` | `storage/faiss` | Persistent per-user FAISS index storage |
| `MAX_UPLOAD_SIZE_MB` | `25` | Enforced via streaming chunk counter |

## 2. Database Setup & Migrations (MySQL 8.0)

1. Create the MySQL schema (`documind_ai`) with `utf8mb4` character set:
   ```sql
   CREATE DATABASE documind_ai CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;
   ```
2. Apply all Alembic migrations (`0001` through `0004`):
   ```powershell
   cd backend
   .\.venv\Scripts\alembic.exe upgrade head
   ```
3. Verify schema readiness via `/api/v1/health?probe_db=true` (returns `"database_status": "connected"`).

## 3. Authentication & Cookie Security

- Authentication issues `HttpOnly`, `SameSite=Lax`, `Secure=true` (when `ENVIRONMENT=production`) cookies alongside a `documind_csrf_token` cookie validated against `X-CSRF-Token` on all `POST`, `PUT`, `PATCH`, and `DELETE` cookie-authenticated requests.
- **HTTPS Requirement:** Serve both frontend and backend behind TLS (HTTPS) on the same site (or reverse-proxy `/api` to FastAPI) so `Secure` `HttpOnly` cookies work cleanly without cross-site cookie blocking.
- **CORS:** `FRONTEND_URL` must match the exact public frontend origin; `allow_credentials=True` never uses wildcard `*` origins.

## 4. Backend & Frontend Startup

### Backend (FastAPI + Uvicorn)
```powershell
cd backend
.\.venv\Scripts\uvicorn.exe app.main:app --host 0.0.0.0 --port 8000 --workers 1
```
> **Note on Workers:** FAISS indexes are stored on local disk and guarded by per-owner in-process `RLock` synchronization. Run a single worker per local FAISS volume (or mount shared storage with external locking if scaling horizontally).

### Frontend (Vite Production Build)
Configure `frontend/.env` with `VITE_API_BASE_URL=/api/v1` (when reverse-proxied on the same origin) or your API HTTPS origin:
```powershell
cd frontend
npm ci
npm run build
```
Serve `frontend/dist/` via Nginx, Caddy, or a CDN, proxying `/api/` to the FastAPI backend.

## 5. Legacy Development Data Ownership Migration

If documents were created before Phase 9 (`owner_id='default'`), they remain isolated and inaccessible to new users. To assign them intentionally to a registered user:
```powershell
cd backend
.\.venv\Scripts\python.exe scripts\claim_default_data.py --email admin@example.com
```
