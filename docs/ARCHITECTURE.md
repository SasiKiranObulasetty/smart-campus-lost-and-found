# System Architecture — Smart Campus Lost & Found

## 1. Overview
Smart Campus Lost & Found replaces fragmented campus notice boards with a centralized full-stack recovery platform built on **FastAPI**, **SQLite + SQLAlchemy 2.0**, **scikit-learn TF-IDF + Token Jaccard matching**, and a responsive single-page **HTML/CSS/JS** dashboard served directly at `/`.

## 2. High-Level Component Diagram

```mermaid
flowchart LR
    UI["Web Dashboard (/static, /)"] -->|REST + Multipart FormData| API["FastAPI App (backend/app.py)"]
    API --> Auth["Auth Service (PBKDF2 + HMAC-SHA256)"]
    API --> Storage["Upload Storage (SHA-256 Hash + Local Files)"]
    API --> Matcher["Matching Engine (TF-IDF Cosine + Jaccard + Metadata)"]
    API --> Notif["Notification Service"]
    API --> Seeder["Idempotent Startup Seeder"]
    Auth --> DB["SQLite via SQLAlchemy ORM"]
    Storage --> Uploads["UPLOAD_DIR (/uploads/*)"]
    Matcher --> DB
    Notif --> DB
    Seeder --> DB
```

## 3. Data Model
- **User (`users`)**: `id`, `full_name`, `email` (unique), `campus_id`, `role` (`student` | `staff`), `password_hash` (`pbkdf2_sha256$...`), `created_at`.
- **Item (`items`)**: `id`, `reporter_id` (FK -> `users.id`), `report_type` (`lost` | `found`), `title`, `description`, `category`, `location`, `date_occurred` (`YYYY-MM-DD`), `tags`, `image_hash`, `image_filename`, `image_url`, `image_mime_type`, `image_size_bytes`, `status` (`open` | `claimed` | `resolved` | `closed`), timestamps.
- **Claim (`claims`)**: `id`, `item_id` (FK -> `items.id`), `matched_item_id` (nullable FK -> `items.id`), `claimant_id` (FK -> `users.id`), `proof_details`, `contact_note`, `status` (`pending` | `approved` | `rejected`), `reviewer_id` (FK -> `users.id`), `review_notes`, `created_at`, `reviewed_at`.
- **Notification (`notifications`)**: `id`, `user_id` (FK -> `users.id`), `event_type`, `title`, `message`, `related_item_id`, `related_claim_id`, `is_read`, `created_at`.

## 4. Hybrid Matching Engine (`backend/services/matching.py`)
Lost and Found reports are paired strictly across opposite `report_type` values (`lost` <-> `found`) among `open` items:
1. **Text Representation**: Title and tags are weighted twice alongside description, location, and category to emphasize object identity.
2. **TF-IDF Cosine Similarity**: Computed with `TfidfVectorizer(ngram_range=(1, 2), stop_words="english")` across the active candidate pool.
3. **Token Jaccard Similarity**: Set intersection-over-union of normalized alphanumeric tokens after stopword removal.
4. **Metadata Bonus** (up to `+0.28`):
   - Same category: `+0.15`
   - Location match (`+0.08` exact, `+0.05` shared building/area tokens)
   - Date proximity (`+0.05` within 1 day, `+0.03` within 3 days, `+0.015` within 7 days)
5. **Image Hash Bonus**:
   - Exact SHA-256 / signature match: `+0.30`
   - 8-char prefix match: `+0.12`
6. **Composite Confidence**:
   `similarity_score = min(1.0, (0.55 * tfidf + 0.45 * jaccard) * 0.72 + metadata_bonus + image_hash_bonus)`
   Converted to `confidence_pct = round(similarity_score * 100, 1)`.

## 5. Authentication & Authorization (`backend/services/auth.py`)
- Passwords hashed via `hashlib.pbkdf2_hmac("sha256", ...)` with a 16-byte cryptographic salt and constant-time comparison (`hmac.compare_digest`).
- Stateless bearer tokens signed with HMAC-SHA256 (`AUTH_SECRET`), carrying `sub`, `email`, `role`, `iat`, and `exp`.
- Role-based access control: `require_staff` enforces `403 Forbidden` when non-staff users attempt claim verification.

## 6. Claim Lifecycle & Notifications
1. Student/user submits a claim (`POST /api/claims`) on an `open` item they did not report -> `Claim.status = "pending"`, notifying staff and the item reporter.
2. Staff verifies (`POST /api/claims/{id}/verify`) with `approved` or `rejected`:
   - `approved`: sets `claim.status = "approved"`, `item.status = "claimed"`, optional `matched_item.status = "resolved"`, supersedes any competing pending claims on the same item, and sends notifications to all affected users.
   - `rejected`: sets `claim.status = "rejected"` with review notes and notifies the claimant.
