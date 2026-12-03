"""End-to-end test of the full hiring flow: job posting → application → scheduling →
feedback → digital offer → e-signature → paperless onboarding → completion.

Runs against TEST_DATABASE_URL (defaults to a temporary SQLite file so it works anywhere;
point it at MySQL to test the real database, e.g.
TEST_DATABASE_URL=mysql+pymysql://talent:talent@localhost:3306/talentflow_test).
"""
from __future__ import annotations

import os
import re
import tempfile
from datetime import date, timedelta

_tmp = tempfile.mkdtemp()
os.environ["DATABASE_URL"] = os.getenv("TEST_DATABASE_URL", f"sqlite:///{_tmp}/test.db")
os.environ["UPLOAD_DIR"] = os.path.join(_tmp, "uploads")
os.environ["ENABLE_SCHEDULER"] = "false"
os.environ["SMTP_HOST"] = ""

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import select  # noqa: E402

from app.database import Base, SessionLocal, engine  # noqa: E402
from app.main import app, run_automations  # noqa: E402
from app.models import (  # noqa: E402
    Application,
    EmailLog,
    Interview,
    Offer,
    Onboarding,
    OnboardingStatus,
    Role,
    SchedulingRequest,
    Stage,
    TaskStatus,
    TaskType,
    User,
)
from app.security import hash_password  # noqa: E402

PDF = b"%PDF-1.4\n1 0 obj<<>>endobj\ntrailer<<>>\n%%EOF"
PNG = b"\x89PNG\r\n\x1a\n" + b"0" * 64


@pytest.fixture(scope="module")
def client():
    Base.metadata.drop_all(bind=engine)
    Base.metadata.create_all(bind=engine)
    db = SessionLocal()
    db.add_all([
        User(full_name="Rita Recruiter", email="rita@test.io", role=Role.recruiter,
             password_hash=hash_password("secret123"), designation="Recruiter"),
        User(full_name="Ivan Interviewer", email="ivan@test.io", role=Role.interviewer,
             password_hash=hash_password("secret123")),
    ])
    db.commit()
    db.close()
    with TestClient(app) as c:
        yield c
    Base.metadata.drop_all(bind=engine)


def login(c: TestClient, email: str) -> None:
    c.post("/logout")
    r = c.post("/login", data={"email": email, "password": "secret123"}, follow_redirects=False)
    assert r.status_code == 303, r.text


def db_get(model, **filters):
    with SessionLocal() as db:
        return db.scalars(select(model).filter_by(**filters)).first()


def test_auth_required(client):
    r = client.get("/dashboard", follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"].startswith("/login")
    r = client.post("/login", data={"email": "rita@test.io", "password": "wrong"})
    assert r.status_code == 401


def test_interviewer_cannot_manage_jobs(client):
    login(client, "ivan@test.io")
    assert client.get("/jobs/new").status_code == 403
    assert client.get("/dashboard").status_code == 200


def test_full_hiring_flow(client):
    # 1. Recruiter posts a job
    login(client, "rita@test.io")
    r = client.post("/jobs/new", data={
        "title": "Backend Engineer", "location": "Bengaluru", "description": "Build APIs.",
        "requirements": "Python\nMySQL", "status": "open", "employment_type": "Full-time",
        "salary_min": "1500000", "salary_max": "2500000", "openings": "1",
    }, follow_redirects=False)
    assert r.status_code == 303
    job_id = int(r.headers["location"].rsplit("/", 1)[1])
    client.post("/logout")

    # 2. Candidate finds it on the careers page and applies
    assert "Backend Engineer" in client.get("/careers").text
    bad = client.post(f"/careers/{job_id}/apply", data={"full_name": "Asha Rao", "email": "asha@example.com",
                      "consent": "1"}, files={"resume": ("cv.exe", b"MZ...", "application/octet-stream")})
    assert bad.status_code == 400 and "Unsupported file type" in bad.text
    r = client.post(f"/careers/{job_id}/apply", data={
        "full_name": "Asha Rao", "email": "asha@example.com", "phone": "+91 9000000000", "consent": "1",
        "years_experience": "4",
    }, files={"resume": ("cv.pdf", PDF, "application/pdf")})
    assert r.status_code == 200 and "Your application is in" in r.text
    dup = client.post(f"/careers/{job_id}/apply", data={"full_name": "Asha Rao", "email": "asha@example.com",
                      "consent": "1"}, files={"resume": ("cv.pdf", PDF, "application/pdf")})
    assert "already applied" in dup.text

    app_row = db_get(Application, job_id=job_id)
    assert app_row.stage == Stage.applied
    assert client.get(f"/track/{app_row.token}").status_code == 200
    assert db_get(EmailLog, to_email="asha@example.com", category="application")

    # 3. Recruiter screens the candidate
    login(client, "rita@test.io")
    client.post(f"/applications/{app_row.id}/stage", data={"to_stage": "screening", "notify": "1"})
    assert db_get(Application, id=app_row.id).stage == Stage.screening
    # invalid transition is rejected
    client.post(f"/applications/{app_row.id}/stage", data={"to_stage": "hired"})
    assert db_get(Application, id=app_row.id).stage == Stage.screening

    # 4. Interviewer publishes availability
    ivan = db_get(User, email="ivan@test.io")
    start = date.today() + timedelta(days=1)
    client.post("/interviews/availability/generate", data={
        "interviewer_id": ivan.id, "start_date": start.isoformat(),
        "end_date": (start + timedelta(days=6)).isoformat(), "day_start": "10:00", "day_end": "12:00",
        "duration": "60", "weekdays": ["0", "1", "2", "3", "4", "5", "6"],
    })

    # 5. Recruiter sends a self-scheduling link; candidate picks a slot
    client.post(f"/applications/{app_row.id}/schedule", data={
        "method": "link", "round_name": "Technical Round", "mode": "video", "interviewer_ids": [str(ivan.id)],
    })
    req = db_get(SchedulingRequest, application_id=app_row.id)
    assert req is not None
    page = client.get(f"/schedule/{req.token}").text
    slot_id = re.search(r'name="slot_id" value="(\d+)"', page).group(1)
    client.post(f"/schedule/{req.token}", data={"slot_id": slot_id})
    iv = db_get(Interview, application_id=app_row.id)
    assert iv and iv.scheduled_by == "candidate"
    assert db_get(Application, id=app_row.id).stage == Stage.interview
    invite = db_get(EmailLog, to_email="asha@example.com", category="interview",
                    attachment_name="interview.ics")
    assert invite is not None
    ics = client.get(f"/interviews/{iv.id}/invite.ics")
    assert ics.status_code == 200 and b"BEGIN:VCALENDAR" in ics.content

    # double-booking the same slot is impossible
    with SessionLocal() as db:
        from app.models import AvailabilitySlot
        assert db.get(AvailabilitySlot, int(slot_id)).is_booked

    # 6. Interviewer submits feedback
    login(client, "ivan@test.io")
    client.post(f"/interviews/{iv.id}/feedback", data={
        "rating": "5", "recommendation": "strong_yes", "feedback_text": "Excellent.", "status": "completed"})
    assert db_get(Interview, id=iv.id).feedback_rating == 5

    # 7. Recruiter creates and sends a digital offer
    login(client, "rita@test.io")
    r = client.post(f"/applications/{app_row.id}/offer/new", data={
        "position_title": "Backend Engineer", "annual_ctc": "2200000", "currency": "INR",
        "joining_date": (date.today() + timedelta(days=30)).isoformat(),
        "expiry_date": (date.today() + timedelta(days=7)).isoformat(),
        "work_location": "Bengaluru", "probation_months": "6",
    }, follow_redirects=False)
    offer_id = int(r.headers["location"].rsplit("/", 1)[1])
    pdf = client.get(f"/offers/{offer_id}/pdf")
    assert pdf.content.startswith(b"%PDF")
    client.post(f"/offers/{offer_id}/send")
    offer = db_get(Offer, id=offer_id)
    assert offer.status.value == "sent"
    assert db_get(Application, id=app_row.id).stage == Stage.offer
    assert db_get(EmailLog, to_email="asha@example.com", category="offer").attachment_name.endswith(".pdf")
    client.post("/logout")

    # 8. Candidate e-signs (wrong name rejected, correct name accepted)
    assert client.get(f"/offer/{offer.token}").status_code == 200
    client.post(f"/offer/{offer.token}/respond", data={"action": "accept", "agree": "1", "signature_name": "Someone"})
    assert db_get(Offer, id=offer_id).status.value == "sent"
    r = client.post(f"/offer/{offer.token}/respond",
                    data={"action": "accept", "agree": "1", "signature_name": "asha rao"}, follow_redirects=False)
    assert r.status_code == 303 and "/onboard/" in r.headers["location"]
    offer = db_get(Offer, id=offer_id)
    assert offer.status.value == "accepted" and offer.signature_name == "asha rao"
    assert db_get(Application, id=app_row.id).stage == Stage.hired

    # 9. Paperless onboarding was created automatically
    ob = db_get(Onboarding, application_id=app_row.id)
    assert ob and ob.employee_id.startswith("EMP")
    with SessionLocal() as db:
        tasks = db.get(Onboarding, ob.id).tasks
        assert len(tasks) >= 10
        task_list = [(t.id, t.task_type, t.form_key) for t in tasks]

    from app.services.onboarding import FORMS
    for task_id, ttype, form_key in task_list:
        url = f"/onboard/{ob.token}/tasks/{task_id}"
        if ttype == TaskType.form:
            data = {name: ("2000-01-01" if kind == "date" else "Female" if name == "gender" else "x")
                    for name, _l, kind, _r in FORMS[form_key]["fields"]}
            client.post(url, data=data)
        elif ttype == TaskType.document:
            client.post(url, files={"document": ("id.png", PNG, "image/png")})
        elif ttype == TaskType.acknowledge:
            client.post(url, data={"agree": "1"})

    # 10. HR reviews everything → onboarding completes
    login(client, "rita@test.io")
    with SessionLocal() as db:
        ids = [t.id for t in db.get(Onboarding, ob.id).tasks if t.status != TaskStatus.approved]
        statuses = {t.task_type: t.status for t in db.get(Onboarding, ob.id).tasks}
    assert statuses[TaskType.document] == TaskStatus.submitted
    first_doc = ids[0]
    client.post(f"/onboarding/tasks/{first_doc}/review", data={"decision": "reject", "comment": "Blurry"})
    with SessionLocal() as db:
        subjects = db.scalars(select(EmailLog.subject).where(EmailLog.to_email == "asha@example.com")).all()
    assert any(s.startswith("Action needed") for s in subjects)
    for tid in ids:
        client.post(f"/onboarding/tasks/{tid}/review", data={"decision": "approve"})
    ob = db_get(Onboarding, id=ob.id)
    assert ob.status == OnboardingStatus.completed

    # Staff pages all render with real data
    for url in ["/dashboard", "/jobs", f"/jobs/{job_id}", "/applications", f"/applications/{app_row.id}",
                "/interviews", "/interviews?tab=past", f"/interviews/{iv.id}", "/interviews/availability",
                "/offers", f"/offers/{offer_id}", "/onboarding", f"/onboarding/{ob.id}", "/outbox", "/profile"]:
        assert client.get(url).status_code == 200, url

    # JSON API
    stats = client.get("/api/stats").json()
    assert stats["applications_by_stage"]["hired"] == 1


def test_background_automations_run(client):
    assert set(run_automations()) == {"reminders", "expired_offers"}
