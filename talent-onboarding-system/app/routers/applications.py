from __future__ import annotations

from fastapi import APIRouter, Depends, Form, HTTPException, Request
from datetime import datetime

from fastapi.responses import FileResponse
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import (
    ACTIVE_STAGES,
    Application,
    Candidate,
    InterviewMode,
    InterviewStatus,
    Job,
    Note,
    Role,
    Stage,
    User,
)
from app.security import current_user, require_recruiter
from app.services import files
from app.services.pipeline import ALLOWED_TRANSITIONS, TransitionError, move_stage
from app.services.scheduling import open_slots
from app.templating import flash, redirect, render

router = APIRouter(prefix="/applications", include_in_schema=False)
PAGE_SIZE = 25


def get_app_or_404(db: Session, app_id: int) -> Application:
    app = db.get(Application, app_id)
    if not app:
        raise HTTPException(404, "Application not found")
    return app


@router.get("")
def list_applications(
    request: Request, stage: str = "", job_id: str = "", q: str = "", page: int = 1,
    user: User = Depends(current_user), db: Session = Depends(get_db),
):
    query = select(Application).join(Candidate).join(Job)
    if stage:
        query = query.where(Application.stage == Stage(stage))
    if job_id:
        query = query.where(Application.job_id == int(job_id))
    if q:
        like = f"%{q.strip()}%"
        query = query.where(or_(Candidate.full_name.like(like), Candidate.email.like(like),
                                Job.title.like(like)))
    total = db.scalar(select(func.count()).select_from(query.subquery()))
    page = max(page, 1)
    apps = db.scalars(
        query.order_by(Application.created_at.desc()).offset((page - 1) * PAGE_SIZE).limit(PAGE_SIZE)
    ).all()
    stage_counts = {k.value: v for k, v in db.execute(
        select(Application.stage, func.count()).group_by(Application.stage)).all()}
    return render(request, "staff/applications_list.html", {
        "apps": apps, "stage": stage, "job_id": job_id, "q": q, "page": page,
        "pages": max(1, -(-total // PAGE_SIZE)), "total": total, "stages": list(Stage),
        "stage_counts": stage_counts,
        "jobs": db.scalars(select(Job).order_by(Job.title)).all(), "active": "applications",
    })


@router.post("/bulk-stage")
async def bulk_stage(request: Request, user: User = Depends(require_recruiter),
                     db: Session = Depends(get_db)):
    """Move several applications at once (from the Candidates list)."""
    form = await request.form()
    back = form.get("back") or "/applications"
    if not back.startswith("/applications"):
        back = "/applications"
    ids = [int(i) for i in form.getlist("ids") if str(i).isdigit()]
    try:
        target = Stage(form.get("to_stage") or "")
    except ValueError:
        flash(request, "Choose a stage to move the selected candidates to.", "error")
        return redirect(back)
    if target in (Stage.offer, Stage.hired):
        flash(request, "Offers are created one candidate at a time.", "error")
        return redirect(back)
    if not ids:
        flash(request, "Select at least one candidate first.", "error")
        return redirect(back)
    moved, skipped = 0, 0
    for app in db.scalars(select(Application).where(Application.id.in_(ids))).all():
        try:
            move_stage(db, app, target, user, note="Bulk update", notify=bool(form.get("notify")))
            moved += 1
        except TransitionError:
            skipped += 1
    db.commit()
    msg = f"Moved {moved} candidate{'s' if moved != 1 else ''} to {target.value.title()}."
    if skipped:
        msg += f" {skipped} skipped because they can’t move to that stage from where they are."
    flash(request, msg, "success" if moved else "error")
    return redirect(back)


@router.get("/{app_id}")
def application_detail(app_id: int, request: Request, user: User = Depends(current_user),
                       db: Session = Depends(get_db)):
    app = get_app_or_404(db, app_id)
    interviewers = db.scalars(
        select(User).where(User.is_active.is_(True), User.role.in_([Role.interviewer, Role.recruiter, Role.admin]))
        .order_by(User.full_name)
    ).all()
    slots = open_slots(db, limit=60)
    now = datetime.now()
    upcoming_iv = next((iv for iv in sorted(app.interviews, key=lambda i: i.start_at)
                        if iv.status == InterviewStatus.scheduled and iv.start_at >= now), None)
    feedback_due = [iv for iv in app.interviews
                    if iv.status == InterviewStatus.scheduled and iv.end_at < now]
    done_ivs = [iv for iv in app.interviews if iv.status == InterviewStatus.completed]
    latest_offer = max(app.offers, key=lambda o: o.created_at) if app.offers else None
    # "Next candidate" shortcut: the next application waiting in the same stage, so a
    # recruiter can work through a stage queue without going back to the list.
    next_in_stage = None
    if app.stage in ACTIVE_STAGES:
        same = select(Application).where(Application.stage == app.stage, Application.id != app.id)
        next_in_stage = db.scalars(same.where(Application.created_at <= app.created_at)
                                   .order_by(Application.created_at.desc()).limit(1)).first() \
            or db.scalars(same.order_by(Application.created_at.desc()).limit(1)).first()
    return render(request, "staff/application_detail.html", {
        "upcoming_iv": upcoming_iv, "feedback_due": feedback_due, "done_ivs": done_ivs,
        "latest_offer": latest_offer, "next_in_stage": next_in_stage,
        "app": app, "cand": app.candidate, "job": app.job,
        "next_stages": sorted(ALLOWED_TRANSITIONS[app.stage], key=lambda s: list(Stage).index(s)),
        "interviewers": interviewers, "slots": slots, "modes": list(InterviewMode),
        "can_edit": user.role in (Role.admin, Role.recruiter), "active": "applications",
        "other_apps": [a for a in app.candidate.applications if a.id != app.id],
    })


@router.post("/{app_id}/stage")
def change_stage(app_id: int, request: Request, to_stage: str = Form(...), note: str = Form(""),
                 notify: str = Form(""), user: User = Depends(require_recruiter),
                 db: Session = Depends(get_db)):
    app = get_app_or_404(db, app_id)
    try:
        target = Stage(to_stage)
        if target in (Stage.offer, Stage.hired):
            raise TransitionError("Use “Create offer” to move a candidate to Offer; "
                                  "they move to Hired automatically when they accept.")
        move_stage(db, app, target, user, note=note.strip() or None, notify=bool(notify))
        db.commit()
        msg = f"{app.candidate.full_name} moved to {target.value.title()}." + (
            " Candidate notified by email." if notify and target in (Stage.screening, Stage.rejected) else "")
        link = None
        if target == Stage.screening:
            link = ("Schedule an interview", f"/applications/{app.id}#schedule")
        elif target in (Stage.rejected, Stage.withdrawn):
            link = ("Undo", f"/applications/{app.id}#stage")
        flash(request, msg, link=link)
    except (TransitionError, ValueError) as exc:
        db.rollback()
        flash(request, str(exc), "error")
    return redirect(f"/applications/{app.id}")


@router.post("/{app_id}/notes")
def add_note(app_id: int, request: Request, body: str = Form(...),
             user: User = Depends(current_user), db: Session = Depends(get_db)):
    app = get_app_or_404(db, app_id)
    if body.strip():
        db.add(Note(application_id=app.id, author_id=user.id, body=body.strip()))
        db.commit()
        flash(request, "Note added.")
    return redirect(f"/applications/{app.id}#notes")


@router.post("/{app_id}/rating")
def set_rating(app_id: int, request: Request, rating: int = Form(...),
               user: User = Depends(require_recruiter), db: Session = Depends(get_db)):
    app = get_app_or_404(db, app_id)
    app.rating = min(max(rating, 1), 5)
    db.commit()
    return redirect(f"/applications/{app.id}")


@router.get("/{app_id}/resume")
def download_resume(app_id: int, user: User = Depends(current_user), db: Session = Depends(get_db)):
    app = get_app_or_404(db, app_id)
    if not app.resume_path:
        raise HTTPException(404, "No resume uploaded")
    try:
        path = files.resolve(app.resume_path)
    except FileNotFoundError:
        raise HTTPException(404, "Resume file is missing")
    return FileResponse(path, media_type=files.media_type(path),
                        filename=app.resume_name or path.name,
                        content_disposition_type="inline")
