# DocuSense AI

Your Documents. Understood by AI.

DocuSense AI is an AI-powered document intelligence platform that transforms static documents into searchable, conversational and actionable knowledge.

Users can upload documents, ask questions, retrieve contextual answers with citations, generate AI-powered summaries, extract insights and explore their documents through an intelligent conversational interface.

## Key Features

- **Grounded RAG Question Answering:** Query single or multiple PDFs in natural language and receive cited answers anchored to exact source page numbers, powered by Google Gemini and FAISS vector retrieval.
- **Semantic Vector Search:** Parse PDFs page by page with PyPDF, split into overlapping chunks, generate Gemini embeddings (`gemini-embedding-001`), and retrieve relevant passages from per-user FAISS `IndexIDMap2` indexes.
- **Whole-Document AI Summaries:** Generate **Brief**, **Detailed**, and **Executive** summaries—including checkpointed map-reduce synthesis for long multi-page documents—with automatic secondary-model failover.
- **Insights, Key Topics & Suggested Questions:** Extract structured findings with verified `[Page N]` citations, named entities, themes, and deduplicated follow-up questions.
- **Multi-Document Comparison:** Compare themes, similarities, differences, and evidence across multiple uploaded PDFs.
- **Private Workspaces & Persistent History:** Argon2 password hashing, JWT `HttpOnly` cookie authentication with CSRF protection, per-user MongoDB & FAISS isolation, and persistent chat sessions.

## Technology Stack

- **Frontend:** React 19, Vite 6, Tailwind CSS v4, React Router, Axios, Lucide React, Framer Motion
- **Backend:** Python 3.12, FastAPI, Uvicorn, Pydantic v2, PyMongo (`AsyncMongoClient`), FAISS CPU, PyPDF, Google Gemini via LangChain & `google-genai`, Tenacity
- **Database:** MongoDB Atlas (database `documind_ai`, idempotent index initialization on startup)

## Project Structure

```text
DocuSense AI/
├── backend/
│   ├── app/
│   │   ├── api/v1/endpoints/   # Auth, documents, chat, health & readiness routes
│   │   ├── core/               # Configuration, Argon2/JWT security, diagnostics
│   │   ├── database/           # PyMongo Async lifecycle & idempotent indexes
│   │   ├── schemas/            # Pydantic request/response contracts
│   │   ├── services/           # PDF extraction, FAISS, RAG, summaries, insights, comparison
│   │   └── main.py             # FastAPI application entrypoint
│   ├── tests/
│   ├── requirements.txt
│   └── .env.example
├── frontend/
│   ├── public/
│   ├── src/
│   │   ├── api/                # Axios client (CSRF/cookies) & API endpoints
│   │   ├── components/         # Navbar, Sidebar, Footer, PDFViewer, BotanicalIllustration
│   │   ├── context/            # AuthContext, ThemeContext
│   │   └── pages/              # Landing, Dashboard, AI Workspace, Summaries, Compare, Library
│   ├── tests/
│   ├── index.html
│   └── package.json
└── PRODUCTION.md               # Production security, MongoDB Atlas, and deployment guide
```

## Local Setup & Installation

### 1. Backend (`backend/`)

```powershell
cd backend
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
Copy-Item .env.example .env
```

Edit `backend/.env` with your `GEMINI_API_KEY`, `MONGODB_URI`, and a strong random `SECRET_KEY`, then start the API server:

```powershell
.\.venv\Scripts\uvicorn.exe app.main:app --reload --port 8000
```

Interactive API documentation is available at `http://127.0.0.1:8000/docs` in development mode, and readiness can be verified at `http://127.0.0.1:8000/ready`.

### 2. Frontend (`frontend/`)

```powershell
cd frontend
npm install
Copy-Item .env.example .env
npm run dev
```

Open `http://localhost:5173` in your browser.

## Verification & Testing

- **Backend tests:**
  ```powershell
  cd backend
  .\.venv\Scripts\pytest.exe -v
  ```
- **Frontend tests & production build:**
  ```powershell
  cd frontend
  node --test tests/*.test.mjs
  npm run build
  ```

For production deployment settings, MongoDB Atlas permissions, backup steps, and troubleshooting, see [PRODUCTION.md](PRODUCTION.md).
