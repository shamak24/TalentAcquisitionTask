"""Candidate-facing pages: careers site, application tracker, self-scheduling,
digital offer acceptance and the new-hire onboarding portal. Access is via unguessable tokens."""
from __future__ import annotations

import re
from datetime import datetime

from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import Response
from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.config import settings
from app.database import get_db
from app.models import (
    Application,
    AvailabilitySlot,
    Candidate,
    Department,
    Interview,
    InterviewStatus,
    Job,
    JobStatus,
    Offer,
    OfferStatus,
    Onboarding,
    OnboardingTask,
    SchedulingRequest,
    Stage,
    TaskType,
)
from app.services import files
from app.services.email import send_email
from app.services.offers import OfferError, accept_offer, decline_offer, render_offer_pdf
from app.services.onboarding import (
    FORMS,
    POLICY_TEXT,
    OnboardingError,
    acknowledge,
    refresh_status,
    submit_document,
    submit_form,
    tasks_by_category,
)
from app.services.pipeline import record_history
from app.services.scheduling import SchedulingError, book_slot, group_slots_by_day, open_slots
from app.templating import flash, redirect, render

router = APIRouter(include_in_schema=False)

EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


# ---------------------------------------------------------------- careers
@router.get("/careers")
def careers(request: Request, q: str = "", department: str = "", db: Session = Depends(get_db)):
    query = select(Job).where(Job.status == JobStatus.open).order_by(Job.created_at.desc())
    if q:
        like = f"%{q}%"
        query = query.where(or_(Job.title.like(like), Job.location.like(like), Job.description.like(like)))
    if department:
        query = query.where(Job.department_id == int(department))
    return render(request, "public/careers.html", {
        "jobs": db.scalars(query).all(), "q": q, "department": department,
        "departments": db.scalars(select(Department).order_by(Department.name)).all(),
    })


def _open_job(db: Session, job_id: int) -> Job:
    job = db.get(Job, job_id)
    if not job or job.status != JobStatus.open:
        raise HTTPException(404, "This position is no longer accepting applications.")
    return job


@router.get("/careers/{job_id}")
def job_page(job_id: int, request: Request, db: Session = Depends(get_db)):
    return render(request, "public/job.html", {"job": _open_job(db, job_id), "f": {}})


@router.post("/careers/{job_id}/apply")
async def apply(
    job_id: int,
    request: Request,
    full_name: str = Form(...),
    email: str = Form(...),
    phone: str = Form(""),
    location: str = Form(""),
    linkedin_url: str = Form(""),
    current_company: str = Form(""),
    years_experience: str = Form(""),
    expected_ctc: str = Form(""),
    notice_period: str = Form(""),
    cover_letter: str = Form(""),
    consent: str = Form(""),
    resume: UploadFile = File(None),
    db: Session = Depends(get_db),
):
    job = _open_job(db, job_id)
    f = {k: v for k, v in locals().items() if isinstance(v, str)}

    def fail(msg: str):
        return render(request, "public/job.html", {"job": job, "f": f, "error": msg}, status_code=400)

    email = email.strip().lower()
    if not full_name.strip():
        return fail("Please enter your full name.")
    if not EMAIL_RE.match(email):
        return fail("Please enter a valid email address.")
    if not consent:
        return fail("Please accept the privacy notice to continue.")
    try:
        years = float(years_experience) if years_experience.strip() else None
    except ValueError:
        return fail("Years of experience must be a number.")

    cand = db.scalar(select(Candidate).where(Candidate.email == email))
    if cand and db.scalar(select(Application).where(Application.job_id == job.id,
                                                   Application.candidate_id == cand.id)):
        return fail("You have already applied for this position. Check your email for the tracking link.")
    try:
        resume_path, resume_name = await files.save_upload(resume, "resumes", files.RESUME_EXTS)
    except files.UploadError as exc:
        return fail(str(exc))

    if not cand:
        cand = Candidate(email=email, full_name=full_name.strip())
        db.add(cand)
    cand.full_name = full_name.strip()
    cand.phone = phone.strip() or cand.phone
    cand.location = location.strip() or cand.location
    cand.linkedin_url = linkedin_url.strip() or cand.linkedin_url
    cand.current_company = current_company.strip() or cand.current_company
    if years is not None:
        cand.years_experience = years
    db.flush()

    app = Application(
        job_id=job.id, candidate_id=cand.id, resume_path=resume_path, resume_name=resume_name,
        cover_letter=cover_letter.strip() or None, expected_ctc=expected_ctc.strip() or None,
        notice_period=notice_period.strip() or None, source="Careers page",
    )
    db.add(app)
    db.flush()
    record_history(db, app, None, Stage.applied, None, "Applied via careers page")
    track_url = f"{settings.BASE_URL}/track/{app.token}"
    send_email(db, cand.email, f"We received your application — {job.title}", "application_received.html",
               {"candidate": cand, "job": job, "track_url": track_url}, category="application")
    if job.hiring_manager:
        send_email(db, job.hiring_manager.email, f"New applicant for {job.title}: {cand.full_name}",
                   "new_applicant_internal.html",
                   {"candidate": cand, "job": job, "app_url": f"{settings.BASE_URL}/applications/{app.id}"},
                   category="application")
    db.commit()
    return render(request, "public/apply_success.html", {"job": job, "cand": cand, "track_url": track_url})


# ---------------------------------------------------------------- tracker
@router.get("/track/{token}")
def track(token: str, request: Request, db: Session = Depends(get_db)):
    app = db.scalar(select(Application).where(Application.token == token))
    if not app:
        raise HTTPException(404, "We couldn't find that application.")
    steps = ["applied", "screening", "interview", "offer", "hired"]
    current = steps.index(app.stage.value) if app.stage.value in steps else -1
    upcoming = [i for i in app.interviews if i.status == InterviewStatus.scheduled and i.end_at >= datetime.now()]
    open_offer = next((o for o in app.offers if o.status == OfferStatus.sent), None)
    pending_req = db.scalar(select(SchedulingRequest).where(
        SchedulingRequest.application_id == app.id, SchedulingRequest.is_used.is_(False)))
    return render(request, "public/track.html", {
        "app": app, "steps": steps, "current": current, "upcoming": upcoming,
        "open_offer": open_offer, "pending_req": pending_req,
    })


# ---------------------------------------------------------------- self-scheduling
def _get_request(db: Session, token: str) -> SchedulingRequest:
    req = db.scalar(select(SchedulingRequest).where(SchedulingRequest.token == token))
    if not req:
        raise HTTPException(404, "This scheduling link is invalid.")
    return req


@router.get("/schedule/{token}")
def schedule_page(token: str, request: Request, db: Session = Depends(get_db)):
    req = _get_request(db, token)
    booked = None
    if req.is_used:
        booked = db.scalar(select(Interview).where(
            Interview.application_id == req.application_id, Interview.scheduled_by == "candidate",
            Interview.status == InterviewStatus.scheduled).order_by(Interview.created_at.desc()))
    days = group_slots_by_day(open_slots(db, req.interviewer_ids, limit=300)) if not req.is_used else {}
    return render(request, "public/schedule.html", {"req": req, "app": req.application, "days": days,
                                                    "booked": booked})


@router.post("/schedule/{token}")
def schedule_book(token: str, request: Request, slot_id: int = Form(...), db: Session = Depends(get_db)):
    req = _get_request(db, token)
    if req.is_used:
        return redirect(f"/schedule/{token}")
    slot = db.get(AvailabilitySlot, slot_id)
    try:
        if not slot or slot.interviewer_id not in req.interviewer_ids:
            raise SchedulingError("Please choose one of the available times.")
        if slot.is_booked:
            # Same time may be free with another interviewer from the pool.
            alt = db.scalar(select(AvailabilitySlot).where(
                AvailabilitySlot.start_at == slot.start_at, AvailabilitySlot.is_booked.is_(False),
                AvailabilitySlot.interviewer_id.in_(req.interviewer_ids)))
            if not alt:
                raise SchedulingError("Sorry, that time was just taken. Please choose another.")
            slot = alt
        book_slot(db, req.application, slot, req.round_name, req.mode, scheduled_by="candidate")
        req.is_used = True
        db.commit()
    except SchedulingError as exc:
        db.rollback()
        flash(request, str(exc), "error")
    return redirect(f"/schedule/{token}")


# ---------------------------------------------------------------- offer
def _get_offer(db: Session, token: str) -> Offer:
    offer = db.scalar(select(Offer).where(Offer.token == token))
    if not offer or offer.status == OfferStatus.draft:
        raise HTTPException(404, "This offer link is invalid.")
    return offer


@router.get("/offer/{token}")
def offer_page(token: str, request: Request, db: Session = Depends(get_db)):
    offer = _get_offer(db, token)
    if offer.status == OfferStatus.sent and offer.expiry_date < datetime.now().date():
        offer.status = OfferStatus.expired
    if not offer.viewed_at:
        offer.viewed_at = datetime.now()
    db.commit()
    return render(request, "public/offer.html", {"offer": offer, "app": offer.application,
                                                 "cand": offer.application.candidate})


@router.get("/offer/{token}/pdf")
def offer_pdf(token: str, db: Session = Depends(get_db)):
    offer = _get_offer(db, token)
    return Response(render_offer_pdf(offer), media_type="application/pdf",
                    headers={"Content-Disposition": 'inline; filename="Offer_Letter.pdf"'})


@router.post("/offer/{token}/respond")
def offer_respond(token: str, request: Request, action: str = Form(...), signature_name: str = Form(""),
                  agree: str = Form(""), reason: str = Form(""), db: Session = Depends(get_db)):
    offer = _get_offer(db, token)
    try:
        if action == "accept":
            if not agree:
                raise OfferError("Please confirm that you have read and accept the terms.")
            ip = request.headers.get("x-forwarded-for", "").split(",")[0].strip() or (
                request.client.host if request.client else None)
            accept_offer(db, offer, signature_name, ip)
            db.commit()
            return redirect(f"/onboard/{offer.application.onboarding.token}?welcome=1")
        decline_offer(db, offer, reason.strip() or None)
        db.commit()
        flash(request, "You have declined the offer. Thank you for letting us know.", "info")
    except OfferError as exc:
        db.commit()  # persist a possible "expired" status change
        flash(request, str(exc), "error")
    return redirect(f"/offer/{token}")


# ---------------------------------------------------------------- onboarding portal
def _get_onboarding(db: Session, token: str) -> Onboarding:
    ob = db.scalar(select(Onboarding).where(Onboarding.token == token))
    if not ob:
        raise HTTPException(404, "This onboarding link is invalid.")
    return ob


@router.get("/onboard/{token}")
def onboard_portal(token: str, request: Request, welcome: int = 0, db: Session = Depends(get_db)):
    ob = _get_onboarding(db, token)
    candidate_tasks = [t for t in ob.tasks if t.task_type != TaskType.hr]
    return render(request, "public/onboard.html", {
        "ob": ob, "cand": ob.application.candidate, "job": ob.application.job,
        "groups": tasks_by_category(ob), "forms": FORMS, "policies": POLICY_TEXT,
        "welcome": welcome, "days_to_go": (ob.start_date - datetime.now().date()).days,
        "my_done": sum(1 for t in candidate_tasks if t.status.value in ("submitted", "approved")),
        "my_total": len(candidate_tasks),
    })


@router.post("/onboard/{token}/tasks/{task_id}")
async def onboard_submit(token: str, task_id: int, request: Request, db: Session = Depends(get_db)):
    ob = _get_onboarding(db, token)
    task = db.get(OnboardingTask, task_id)
    if not task or task.onboarding_id != ob.id:
        raise HTTPException(404, "Task not found")
    form = await request.form()
    try:
        if task.task_type == TaskType.form:
            submit_form(task, {k: str(v) for k, v in form.items()})
        elif task.task_type == TaskType.document:
            stored, original = await files.save_upload(form.get("document"), f"onboarding/{ob.id}",
                                                       files.DOCUMENT_EXTS)
            submit_document(task, stored, original)
        elif task.task_type == TaskType.acknowledge:
            if not form.get("agree"):
                raise OnboardingError("Please tick the box to acknowledge.")
            acknowledge(task)
            refresh_status(db, ob)
        else:
            raise OnboardingError("This item is handled by HR.")
        db.commit()
        flash(request, f"“{task.title}” submitted.")
    except (OnboardingError, files.UploadError) as exc:
        db.rollback()
        flash(request, str(exc), "error")
    return redirect(f"/onboard/{token}#task-{task.id}")
