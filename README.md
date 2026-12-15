# Smart Campus Lost & Found

A full-stack campus recovery platform built with **FastAPI**, **SQLite / SQLAlchemy**, **scikit-learn (TF-IDF + Token Jaccard matching)**, and an interactive single-page **HTML / CSS / JavaScript** dashboard served directly at `/`.

---

## Overview & Problem

On college and university campuses, students and staff regularly lose high-value and essential items—student ID cards, laptops, textbooks, dorm keys, and accessories. Physical notice boards, fragmented group chats, and manual paper logs fail because:
- Lost reports and found turn-ins are recorded in separate places with inconsistent descriptions.
- There is no automated way to pair a newly turned-in item with an earlier lost report.
- Ownership claims lack a structured verification trail between students and campus staff.

## Motivation & Objectives

Smart Campus Lost & Found centralizes lost/found reporting, automated similarity matching, claim verification, and user notifications into a single deployable web application:
1. **Standardize intake** with structured categories, locations, dates, tags, and multipart photo uploads with SHA-256 hashing.
2. **Automate discovery** by ranking opposite-type (`lost` ↔ `found`) candidates using TF-IDF cosine similarity, token Jaccard overlap, metadata proximity, and image hash bonuses.
3. **Enforce accountability** through role-based claim verification (`student` vs. `staff`) and an auditable notification feed.

---

## Key Features

- **PBKDF2 & HMAC-SHA256 Authentication**: Student and staff registration/login using salted `pbkdf2_hmac("sha256", ...)` password hashing and stateless HMAC-SHA256 signed bearer tokens (`backend/services/auth.py`).
- **Lost & Found Reporting + Multipart Uploads**: Supports both JSON (`POST /api/items`) and `multipart/form-data` with optional image uploads (`POST /api/items/upload`), validating file extensions/size, computing SHA-256 `image_hash`, and serving uploaded thumbnails at `/uploads/{filename}`.
- **Hybrid Matching Engine**: Pairs open `lost` and `found` reports (`GET /api/items/{id}/matches`, `GET /api/matches/suggestions`) with a transparent score breakdown:
  - **TF-IDF Cosine Similarity** (`ngram_range=(1, 2)`)
  - **Token Jaccard Similarity** (normalized alphanumeric tokens minus stopwords)
  - **Metadata Bonus** (category match, campus location overlap, date proximity)
  - **Image Hash Bonus** (exact SHA-256 match or 8-character prefix match)
- **Claim Submission & Staff Verification Workflow**: Authenticated users submit ownership proof (`POST /api/claims`); campus staff (`role == "staff"`) approve or reject claims (`POST /api/claims/{id}/verify`), transitioning item statuses (`open` → `claimed` / `resolved`), superseding competing pending claims, and rejecting unauthorized student attempts with `403 Forbidden`.
- **Notification Feed**: Automatically generates unread notifications on high-confidence matches and claim decisions (`GET /api/notifications`, `PATCH /api/notifications/{id}/read`, `POST /api/notifications/read-all`).
- **Idempotent Startup Seeding**: Populates realistic, zero-PII campus demo accounts, items, a pending claim, and initial notifications from `data/seed_data.json` when the database is empty.
- **Interactive Tabbed Dashboard**: Served at `/` with five views—**Browse & Search**, **Report Lost / Found**, **Match Suggestions**, **Claims & Staff Verification**, and **Notifications**.

---

## Tech Stack

| Layer | Technology |
| :--- | :--- |
| **Backend API** | FastAPI, Uvicorn, Pydantic v2, Python-Multipart |
| **Database & ORM** | SQLite, SQLAlchemy 2.x |
| **Matching Engine** | scikit-learn (`TfidfVectorizer`, `cosine_similarity`), NumPy, Python set Jaccard |
| **Security & Auth** | `hashlib.pbkdf2_hmac` (SHA-256), `hmac` signed bearer tokens |
| **Frontend UI** | Vanilla HTML5, CSS3, ES6+ JavaScript (`fetch` API) |
| **Testing** | Pytest, FastAPI `TestClient` (`httpx`) |
| **Deployment** | Docker (`deploy/Dockerfile`), Docker Compose (`deploy/docker-compose.yml`), Render (`deploy/render.yaml`) |

---

## Architecture

```mermaid
flowchart LR
    Browser["Interactive Tabbed Dashboard (/)"] -->|"REST JSON & Multipart Upload"| FastAPI["FastAPI App (backend/app.py)"]
    FastAPI --> Auth["PBKDF2 + HMAC Auth (services/auth.py)"]
    FastAPI --> Storage["Upload Storage & SHA-256 (services/storage.py)"]
    FastAPI --> Matcher["TF-IDF + Jaccard Matcher (services/matching.py)"]
    FastAPI --> Notif["Notifications (services/notifications.py)"]
    FastAPI --> Seeder["Idempotent Seeder (services/seed.py)"]
    Auth --> SQLite["SQLite + SQLAlchemy ORM (backend/db.py, models.py)"]
    Matcher --> SQLite
    Notif --> SQLite
    Seeder --> SQLite
    Storage --> Files["Local Upload Directory (/uploads/*)"]
```

See [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) for the complete schema, scoring weights, and claim state machine.

---

## Directory Structure

```text
Smart_Campus_Lost_and_Found/
├── backend/
│   ├── __init__.py
│   ├── app.py                  # FastAPI app, lifespan, API routes, static UI mount
│   ├── config.py               # Environment-driven Settings
│   ├── db.py                   # SQLAlchemy engine, session factory, init_db
│   ├── models.py               # ORM models: User, Item, Claim, Notification
│   ├── schemas.py              # Pydantic request/response schemas & validators
│   └── services/
│       ├── __init__.py
│       ├── auth.py             # PBKDF2 hashing, HMAC tokens, RBAC dependencies
│       ├── matching.py         # TF-IDF cosine + Jaccard + metadata + image hash scorer
│       ├── notifications.py    # Notification creation helper
│       ├── seed.py             # Idempotent startup DB seeder
│       └── storage.py          # Multipart validation, SHA-256 hashing, file persistence
├── data/
│   ├── seed_data.json          # Zero-PII campus demo users & items
│   └── uploads/.gitkeep
├── deploy/
│   ├── .env.example
│   ├── Dockerfile
│   ├── docker-compose.yml
│   └── render.yaml
├── docs/
│   └── ARCHITECTURE.md
├── frontend/
│   ├── index.html
│   ├── styles.css
│   └── app.js
├── tests/
│   ├── conftest.py             # Isolated tmp_path SQLite DB & TestClient fixtures
│   ├── test_auth.py
│   ├── test_claims_and_notifications.py
│   ├── test_items_and_uploads.py
│   ├── test_matching.py
│   └── test_seed_and_health.py
├── .gitignore
├── README.md
└── requirements.txt
```

---

## Prerequisites & Setup

- **Python**: 3.11+ (tested on Python 3.14.0)
- **Install dependencies**:

```bash
python -m venv .venv
# Linux / macOS:
source .venv/bin/activate
# Windows PowerShell:
# .\.venv\Scripts\Activate.ps1

pip install -r requirements.txt
```

---

## Environment Variables

Copy `deploy/.env.example` to `.env` if you want to customize runtime settings:

| Variable | Default | Description |
| :--- | :--- | :--- |
| `DATABASE_URL` | `sqlite:///./data/campus_lost_found.db` | SQLAlchemy database connection URL |
| `UPLOAD_DIR` | `./data/uploads` | Local directory for multipart image uploads |
| `AUTH_SECRET` | `dev-only-change-me-in-production-campus-lost-found` | HMAC-SHA256 signing key for bearer tokens (override in production) |
| `TOKEN_TTL_SECONDS` | `86400` | Bearer token lifetime in seconds |
| `PBKDF2_ITERATIONS` | `120000` | PBKDF2-HMAC-SHA256 work factor |
| `MAX_UPLOAD_BYTES` | `5242880` | Maximum allowed upload size (5 MiB) |
| `SEED_ON_STARTUP` | `true` | Seed sample campus data when database tables are empty |
| `MATCH_NOTIFY_THRESHOLD` | `0.35` | Minimum similarity score (0–1) to emit match notifications |

---

## Verified Run & Test Commands

### Run the Application Locally

```bash
uvicorn backend.app:app --reload --host 127.0.0.1 --port 8000
```

Open `http://127.0.0.1:8000/` for the interactive dashboard, or `http://127.0.0.1:8000/docs` for Swagger UI and `http://127.0.0.1:8000/health` for the health check.

Seeded demo credentials available in the Sign In modal (for local/demo use only):
- **Student 1**: `student1@campus.edu` / `StudentPass123!`
- **Student 2**: `student2@campus.edu` / `StudentPass123!`
- **Staff**: `staff@campus.edu` / `StaffPass123!`

### Run the Test Suite

Verified against an isolated temporary SQLite database (`tmp_path`):

```bash
python -m pytest tests -v
```

Observed result: **17 passed, 0 failed** (`tests/test_auth.py`, `tests/test_claims_and_notifications.py`, `tests/test_items_and_uploads.py`, `tests/test_matching.py`, `tests/test_seed_and_health.py`).

---

## Deployment

Configuration manifests are provided in `deploy/`:
- `deploy/Dockerfile` and `deploy/docker-compose.yml` for containerized deployment on port `8000` with persistent volume storage for SQLite and uploads.
- `deploy/render.yaml` for Render Python web service deployment with `/health` checks and auto-generated `AUTH_SECRET`.

*Note: `deploy/Dockerfile` and `deploy/docker-compose.yml` are ready for container environments, but container image builds were not executed locally because a Docker daemon is not installed on the local Windows host.*

---

## Limitations

- **Single-node SQLite & local upload disk**: Suitable for campus pilots or small-to-medium workloads; horizontal scaling would require migrating `DATABASE_URL` to PostgreSQL and `UPLOAD_DIR` to object storage (e.g., S3/GCS).
- **Exact content image hashing**: Image matching compares SHA-256 byte digests (exact file or 8-char prefix match) rather than perceptual image embeddings (pHash/CLIP).
- **In-app notifications only**: Notifications are stored in SQLite and displayed in the dashboard feed rather than sent via external email or SMS gateways.
