<div align="center">

<img src="assets/logo.svg" width="88" alt="AiQuizForge logo" />

# AiQuizForge

**Turn Markdown notes into adaptive quizzes — and actually remember them.**

Structure-aware chunking · question quality gates · BKT mastery · SM-2 spaced review · self-hosted

[![Python](https://img.shields.io/badge/Python-3.11-3776AB?logo=python&logoColor=white)](https://github.com/boluo140716/AiQuizForge-System)
[![Django](https://img.shields.io/badge/Django-5.2-092E20?logo=django&logoColor=white)](https://github.com/boluo140716/AiQuizForge-System)
[![Vue](https://img.shields.io/badge/Vue-3-4FC08D?logo=vue.js&logoColor=white)](https://github.com/boluo140716/AiQuizForge-System)
[![FastAPI](https://img.shields.io/badge/FastAPI-0.136-009688?logo=fastapi&logoColor=white)](https://github.com/boluo140716/AiQuizForge-System)
[![MySQL](https://img.shields.io/badge/MySQL-8.0-4479A1?logo=mysql&logoColor=white)](https://github.com/boluo140716/AiQuizForge-System)
[![Redis](https://img.shields.io/badge/Redis-7-DC382D?logo=redis&logoColor=white)](https://github.com/boluo140716/AiQuizForge-System)
[![Docker](https://img.shields.io/badge/Docker-Compose-2496ED?logo=docker&logoColor=white)](https://github.com/boluo140716/AiQuizForge-System)
[![License](https://img.shields.io/badge/License-MIT-green)](LICENSE)

**English** | [简体中文](README.zh-CN.md)

</div>

---

## Why AiQuizForge?

Most AI quiz tools stop at “generate questions”. AiQuizForge closes the learning loop:

1. **Write** a Markdown note.
2. **Generate** single-choice, multiple-choice and true/false questions with structure-aware chunking and question-quality gates.
3. **Answer** and update a Bayesian Knowledge Tracing (BKT) mastery estimate for each knowledge point.
4. **Practice** adaptively at the edge of your ability (Zone of Proximal Development).
5. **Review** with SM-2 spaced repetition before you forget.

## Screenshots

| Notes workspace | AI-generated quiz |
|:---:|:---:|
| ![Notes workspace](assets/screenshots/notes.png) | ![Quiz](assets/screenshots/quiz.png) |

| Learning analytics | Answer history |
|:---:|:---:|
| ![Learning analytics](assets/screenshots/analytics.png) | ![Answer history](assets/screenshots/history.png) |

| Markdown editor | Profile |
|:---:|:---:|
| ![Markdown editor](assets/screenshots/editor.png) | ![Profile](assets/screenshots/profile.png) |

| Generation progress | Mastery ranking |
|:---:|:---:|
| ![Generation progress](assets/screenshots/generating.png) | ![Mastery ranking](assets/screenshots/mastery-rank.png) |

| Due reviews | Trash |
|:---:|:---:|
| ![Due reviews](assets/screenshots/review-due.png) | ![Trash](assets/screenshots/trash.png) |

## Features

### Learning loop
- **Markdown-first notes** — single-column editor with edit/preview toggle and word count.
- **Long-note generation** — structure-aware chunking at Markdown headings and sentence boundaries, concurrent model calls inside the AI service, 1–10 single-choice, multiple-choice and true/false questions (selectable type mix, round-robin allocation).
- **Question quality gate** — type-aware option count and answer-set validation, duplicate/all-of-the-above/similar options, stem-equals-option, similarity dedupe; multiple-choice uses all-or-nothing grading to keep the BKT binary observation consistent.
- **Knowledge points & BKT** — automatic KP extraction, question tagging, per-KP mastery.
- **Adaptive practice** — ZPD selection with a coverage reward, across notes and notebooks.
- **SM-2 review** — due queue, review quizzes, scheduling, with intervals adjusted by KP mastery.
- **Learning analytics** — KP radar, mastery ranking, accuracy curve, weak-point table, targeted practice.
- **Data protection** — soft delete for notebooks/notes, trash restore and permanent purge, full learning-data JSON export.
- **Interoperability** — import Markdown/TXT, export questions to CSV.

### Engineering
- **Reliable async generation** — Celery + Redis, idempotency keys, exponential backoff with jitter, DLQ (`failed_task`), stuck-task watchdog, SSE progress.
- **Shared state** — Redis-backed cache and rate limiting, so shared state does not depend on local process memory.
- **Observability** — `/health/`, Prometheus `/metrics/`, optional Prometheus + Grafana stack.
- **Tests** — 197 Django tests, AI-side chunking/quality/question-type tests, query-count regression tests; 3 mechanism-level fault-injection checks passed.
- **Auth security** — login failure lockout, endpoint throttling, refresh token in an httpOnly cookie with rotation/blacklisting, immediate token revocation on logout/password change/reset, email verification codes for registration and password reset, one-time SSE tickets.

## Architecture

```mermaid
flowchart LR
  UI["Vue 3 + Element Plus"] --> API["Django REST API"]
  API --> DB[("MySQL 8")]
  API --> REDIS[("Redis")]
  API --> WORKER["Celery Worker / Beat"]
  WORKER --> AI["FastAPI AI Service"]
  AI --> LLM["DeepSeek / OpenAI-compatible LLM"]
```

| Layer | Stack |
|---|---|
| Frontend | Vue 3.5, Vite, Element Plus, Pinia, ECharts |
| Backend | Django 5.2, DRF, SimpleJWT, Celery, Redis |
| Database | MySQL 8.0 |
| AI service | FastAPI 0.136, Pydantic 2.13, OpenAI SDK, structure-aware chunking + quality gate |
| Infra | Docker Compose, Nginx, Prometheus, Grafana |

## Quick start

**Requirements:** Docker Desktop + Docker Compose v2.

```bash
git clone https://github.com/boluo140716/AiQuizForge-System.git
cd AiQuizForge-System

# 1. Configure secrets (root .env is gitignored)
cp .env.example .env
# edit .env: set SECRET_KEY, DB_PASSWORD, REDIS_PASSWORD, AI_SERVICE_TOKEN
# for an existing data volume keep DB_PASSWORD=root / REDIS_PASSWORD=123456

# 2. Configure the AI service
cp ai_service/.env.example ai_service/.env
# edit ai_service/.env and set LLM_API_KEY, LLM_BASE_URL, LLM_MODEL
# INTERNAL_TOKEN must match AI_SERVICE_TOKEN in the root .env

# 3. Start everything
docker compose up -d --build
```

Open **http://localhost:3000**.

### Demo account

```bash
docker compose exec backend python scripts/seed_demo.py
```

Then sign in with **`demo` / `demo12345`**.

### Environment variables

| Variable | Where | Description |
|---|---|---|
| `SECRET_KEY` | root `.env` | Django signing key, use a long random string |
| `DB_PASSWORD` / `REDIS_PASSWORD` | root `.env` | Database and Redis passwords |
| `AI_SERVICE_TOKEN` | root `.env` | Internal token used by the backend to call the AI service |
| `DEBUG` / `ALLOWED_HOSTS` | root `.env` | Default `false` / `localhost,127.0.0.1,backend`; add your host/IP when needed |
| `AUTH_COOKIE_SECURE` | root `.env` | Set `true` when serving over HTTPS |
| `EMAIL_*` / `DEFAULT_FROM_EMAIL` | root `.env` | Default is the console backend (codes appear in `docker compose logs -f backend`); switch to SMTP for real delivery |
| `LLM_API_KEY` | `ai_service/.env` | API key for an OpenAI-compatible provider |
| `LLM_BASE_URL` | `ai_service/.env` | e.g. `https://api.deepseek.com/v1` |
| `LLM_MODEL` | `ai_service/.env` | e.g. `deepseek-chat` |
| `USE_MOCK` | `ai_service/.env` | `true` to skip LLM calls during development |
| `INTERNAL_TOKEN` | `ai_service/.env` | Must match `AI_SERVICE_TOKEN` in the root `.env` |

> **Security:** secrets live only in the gitignored root `.env`; `docker-compose.yml` contains no hardcoded passwords or keys. Change all `.env.example` placeholders before public deployment, enable HTTPS and set `AUTH_COOKIE_SECURE=true`.

> **Account security:** registration requires an email verification code (visible in `docker compose logs -f backend` by default); login is locked for 15 minutes after 5 consecutive failures; refresh tokens are stored in an httpOnly cookie and rotated on every refresh; logout, password change and password reset revoke old tokens immediately.

## Testing

```bash
# Backend (Linux/macOS)
docker compose run --rm --no-deps --entrypoint python \
  -v "$(pwd)/backend:/app" backend manage.py test

# Backend (Windows PowerShell)
docker compose run --rm --no-deps --entrypoint python `
  -v "D:/path/to/AiQuizForge-System/backend:/app" backend manage.py test

# AI-side chunking + quality tests
docker compose exec ai-service python tests/test_quality.py
```

## Observability

```bash
docker compose --profile monitoring up -d prometheus grafana
```

| Endpoint | URL |
|---|---|
| Health check | http://localhost:8000/health/ |
| Prometheus metrics | http://localhost:8000/metrics/ |
| Prometheus UI | http://localhost:9090 |
| Grafana | http://localhost:3001 (`admin` / `admin`) |

The Grafana datasource and the **QuizForge Overview** dashboard are provisioned automatically from `monitoring/`.

## Project structure

```
AiQuizForge-System/
├── backend/            # Django REST API, BKT, adaptive selection, SM-2, Celery
├── frontend/           # Vue 3 SPA, Element Plus, ECharts
├── ai_service/         # FastAPI + LLM prompt/chunking/quality pipeline
├── monitoring/         # Prometheus + Grafana provisioning
├── assets/             # README logo and screenshots
├── docker-compose.yml
└── README.md
```

## License

MIT — see [LICENSE](LICENSE).
