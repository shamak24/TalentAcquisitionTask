# TalentFlow: Talent Acquisition & Onboarding

TalentFlow covers the whole hiring process, from **job posting to the first day on the job**, in one system.
It is built with **Python (FastAPI)** and a **MySQL** database, and has server-rendered pages.

| Module | What it does |
|---|---|
| **Applicant Tracking System (ATS)** | Job postings, a public careers site, resume upload, a pipeline board (Applied → Screening → Interview → Offer → Hired), ratings, notes, stage history and search/filters |
| **Automated Interview Scheduling** | Interviewers publish availability. Recruiters can **auto-book the earliest free slot**, pick a slot, or **email a self-scheduling link** to the candidate. `.ics` calendar invites, video links, 24-hour reminders, scorecards and conflict/double-booking protection are included |
| **Digital Offer Letters** | Branded **PDF offer letters**, sent by email with a secure link. The candidate **e-signs online** (typed name, timestamp and IP are recorded) or declines. Opens are tracked and offers expire automatically |
| **Paperless Onboarding** | Accepting an offer **automatically creates** an onboarding checklist. The new hire fills forms, uploads documents and acknowledges policies in a portal. HR approves or rejects each item and tracks progress through to Day 1 |

---

## Quick start

### Option A: Local Python + MySQL

**Requirements:** Python 3.11+ and MySQL 8 (MariaDB 10.6+ also works).

```bash
# 1. Create the database and user
mysql -u root -p -e "CREATE DATABASE talentflow CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;
  CREATE USER 'talent'@'localhost' IDENTIFIED BY 'talent';
  GRANT ALL ON talentflow.* TO 'talent'@'localhost'; FLUSH PRIVILEGES;"

# 2. Install dependencies
python -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -r requirements.txt

# 3. Configure (edit DATABASE_URL if your credentials differ)
cp .env.example .env               # Windows: copy .env.example .env

# 4. Create the tables and load demo data
python -m scripts.seed             # use --reset to wipe and re-seed

# 5. Run
uvicorn app.main:app --reload
```

Then open <http://localhost:8000>.

### Option B: Docker (optional)

```bash
docker compose up --build
```

This starts MySQL 8 and the app, then seeds the demo data.

### Demo accounts (password `Password@123`)

| Role | Email | Can do |
|---|---|---|
| Admin | `admin@acme.example` | Everything, including managing users and departments |
| Recruiter | `priya@acme.example` | Jobs, pipeline, scheduling, offers, onboarding, outbox |
| Interviewer | `rahul@acme.example` | Their own availability, interviews and scorecards |

Candidates don't need an account. They use the public careers page and private links
that are emailed to them for tracking, scheduling, the offer and onboarding.

---

## A 3-minute demo walkthrough

1. **Careers site** (`/careers`): open a role and apply with any PDF resume. You'll get a private *tracking link*.
2. Sign in as **Priya** (recruiter). The **Dashboard** shows KPIs, the hiring funnel, upcoming interviews and activity.
3. **Candidates**: open the new applicant and move them to **Screening**. The candidate is emailed automatically.
4. **Schedule an interview** on the candidate page:
   - *Auto-schedule* books the earliest free slot in the interviewer pool and sends calendar invites, or
   - *Candidate picks* emails a link. Open it from the *Candidate portal* box and pick a time.
5. Sign in as **Rahul** (interviewer) and submit the **scorecard**.
6. As Priya, click **Create offer**. Preview the **PDF**, then **Send**.
7. Open the offer link as the candidate and **e-sign** it with the full name.
   The candidate becomes **Hired**, and the **onboarding portal** opens with a generated employee ID.
8. In the portal, fill the forms, upload documents and acknowledge the policies.
9. As Priya, go to **Onboarding** and approve or reject each item. When everything is approved, onboarding is marked **Completed**
   and the "You're all set for Day 1" email goes out.
10. **Email outbox** shows every automated email exactly as the candidate or interviewer sees it, including attachments.

> SMTP is optional. Without it, emails are stored and previewed in the **Outbox**. To send real emails, set
> `SMTP_HOST`, `SMTP_USER` and `SMTP_PASSWORD` in `.env` (for example, a Gmail app password or Mailtrap).

---

## Automations

| Trigger | What happens automatically |
|---|---|
| Candidate applies | Confirmation email with a tracking link; the hiring manager is notified |
| Stage → Screening / Rejected | Status email to the candidate (polite rejection template) |
| Interview booked (auto, manual or self-booked) | Stage moves to Interview; `.ics` invites go to the candidate and interviewer; video link is generated |
| Interview cancelled | Slot is freed and the candidate is notified |
| 24h before an interview | Reminder emails *(background job)* |
| Offer sent | PDF generated and attached; stage moves to Offer; any older open offer is withdrawn |
| Offer viewed | Open time is recorded |
| Offer past expiry | Marked *expired* *(background job)* |
| Offer accepted (e-signed) | Stage moves to Hired; signed PDF is regenerated; **onboarding is created** with a 14-item checklist and employee ID; welcome email to the new hire; recruiter is notified |
| Offer declined | Stage moves to Withdrawn; recruiter is notified with the reason |
| Onboarding item rejected | New hire is emailed with the reviewer's comment |
| All onboarding items approved | Onboarding is marked complete; "ready for Day 1" email |

The background job runs inside the app every `SCHEDULER_INTERVAL_SECONDS` (default 5 minutes). No extra worker is needed.

---

## Architecture

```
Browser (staff UI · careers site · candidate portals)
        │  Jinja2 server-rendered pages + small vanilla JS
        ▼
FastAPI app (app/main.py)
  ├─ routers/      HTTP layer: auth, dashboard, jobs, applications, interviews,
  │                offers, onboarding, outbox, users, public (candidate), api (JSON)
  ├─ services/     business logic: pipeline · scheduling · offers (PDF, e-sign)
  │                onboarding · email · files
  ├─ models.py     SQLAlchemy 2.0 ORM (14 tables)
  └─ background    asyncio loop → reminders + offer expiry
        │  SQLAlchemy + PyMySQL
        ▼
MySQL 8 (schema: sql/schema.sql)        uploads/ (resumes, documents, offer PDFs)
```

The routers stay thin: they parse input and call **services**, which hold all the business rules and
automations. The services can be tested and reused without HTTP; the seed script and the tests call them directly.

### Data model

```mermaid
erDiagram
    users ||--o{ jobs : "hiring manager"
    departments ||--o{ jobs : has
    jobs ||--o{ applications : receives
    candidates ||--o{ applications : submits
    applications ||--o{ application_stage_history : "audit trail"
    applications ||--o{ application_notes : has
    applications ||--o{ interviews : has
    applications ||--o{ scheduling_requests : "self-schedule links"
    users ||--o{ interviewer_availability : publishes
    interviewer_availability ||--o| interviews : "booked as"
    users ||--o{ interviews : conducts
    applications ||--o{ offers : has
    applications ||--o| onboardings : "after acceptance"
    onboardings ||--o{ onboarding_tasks : checklist
    email_log }o--|| candidates : "sent to (by email)"
```

All tables: `users`, `departments`, `jobs`, `candidates`, `applications`, `application_stage_history`,
`application_notes`, `interviewer_availability`, `interviews`, `scheduling_requests`, `offers`,
`onboardings`, `onboarding_tasks`, `email_log`. The full DDL is in [`sql/schema.sql`](sql/schema.sql).

### Design decisions

- **The pipeline is a state machine.** `ALLOWED_TRANSITIONS` in `services/pipeline.py` blocks invalid moves
  (for example Applied → Hired). Every change is written to `application_stage_history` as an audit trail.
- **No double-booking.** The slot row is locked with `SELECT … FOR UPDATE` when booking, and a candidate's interviews
  are checked for overlap. When a candidate self-books a time that was just taken, the system picks the same time
  with another interviewer from the pool if one is free.
- **Candidates use token links, not accounts.** Each application, scheduling request, offer and onboarding has a
  256-bit random token, so candidates never need to register.
- **E-signature evidence.** The typed name must match the candidate's name. The timestamp and IP are stored and printed
  on the regenerated signed PDF.
- **Uploads.** Extension allow-list, size limit, magic-byte check (a renamed `.exe` is rejected), random stored file names,
  and path-traversal protection when serving files.
- **Security.** PBKDF2-SHA256 password hashing (260k iterations), signed session cookies (`SameSite=Lax`) and
  role-based access per route. Sensitive onboarding fields (PAN, account number) are masked in the HR view.
  Email previews are shown in a sandboxed iframe with scripts disabled.

---

## REST API

Interactive docs are at **`/docs`** (Swagger). Staff endpoints use the same session cookie, so log in first.

| Method | Endpoint | Description |
|---|---|---|
| GET | `/api/jobs` | Open positions (public) |
| GET | `/api/applications?stage=&job_id=` | List applications |
| GET | `/api/applications/{id}` | Application detail |
| POST | `/api/applications/{id}/stage` | Move stage `{ "to_stage": "screening", "note": "...", "notify": true }` |
| GET | `/api/interviews` | Upcoming interviews |
| GET | `/api/slots?interviewer_id=` | Open availability slots |
| GET | `/api/stats` | Funnel and offer statistics |

---

## Tests

```bash
pytest -q                                   # uses a temporary SQLite DB
TEST_DATABASE_URL=mysql+pymysql://talent:talent@localhost:3306/talentflow_test pytest -q   # against MySQL
```

`tests/test_flow.py` drives the **entire lifecycle through the HTTP layer**:

1. Post a job.
2. Apply, and check that bad and duplicate uploads are rejected.
3. Screen the candidate, and check that an invalid stage move is blocked.
4. Generate availability and send a self-scheduling link; the candidate books a slot (with a `.ics` invite).
5. Submit the scorecard.
6. Create the offer and its PDF, then send it.
7. Check that a wrong signature is refused and the correct one accepted.
8. Check the onboarding is created automatically, submit forms, documents and acknowledgements, then reject and approve items.
9. Check the onboarding is marked completed, and that all staff pages and the API respond.

Role-based access and the background jobs are tested too.

---

## Project structure

```
talent-onboarding-system/
├── app/
│   ├── main.py              # app factory, middleware, error handlers, background loop
│   ├── config.py            # settings from env / .env
│   ├── database.py          # engine + session
│   ├── models.py            # ORM models & enums
│   ├── security.py          # hashing, session auth, RBAC
│   ├── templating.py        # Jinja2 filters (₹ formatting, badges, dates), flash messages
│   ├── routers/             # one module per area (+ public.py for candidates, api.py for JSON)
│   ├── services/            # pipeline, scheduling, offers, onboarding, email, files
│   ├── templates/           # staff/, public/, emails/ (HTML email templates)
│   └── static/              # css/app.css (design system), js/app.js, self-hosted font & icons
├── scripts/seed.py          # realistic demo data (uses the real services)
├── sql/schema.sql           # MySQL DDL
├── tests/test_flow.py       # end-to-end lifecycle test
├── requirements.txt · .env.example · Dockerfile · docker-compose.yml
```

## Possible extensions

- Google/Microsoft Calendar sync for interviewer availability (OAuth)
- Integration with a DocuSign/Adobe Sign provider for legally qualified e-signatures
- Resume parsing and keyword scoring against job requirements
- Celery/Redis for the background jobs at larger scale, plus CI/CD deployment with GitHub Actions
