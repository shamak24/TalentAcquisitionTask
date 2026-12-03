from __future__ import annotations

from datetime import date, datetime, time, timedelta

from fastapi import APIRouter, Depends, Form, HTTPException, Request
from fastapi.responses import Response
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import (
    Application,
    AvailabilitySlot,
    Interview,
    InterviewMode,
    InterviewStatus,
    Role,
    User,
)
from app.security import current_user, require_recruiter
from app.services.scheduling import (
    SchedulingError,
    book_slot,
    build_ics,
    cancel_interview,
    create_scheduling_request,
    find_earliest_slot,
    generate_slots,
)
from app.templating import flash, redirect, render

router = APIRouter(include_in_schema=False)

RECOMMENDATIONS = [("strong_yes", "Strong hire"), ("yes", "Hire"), ("no", "No hire"), ("strong_no", "Strong no hire")]


def _get_interview(db: Session, interview_id: int, user: User) -> Interview:
    iv = db.get(Interview, interview_id)
    if not iv:
        raise HTTPException(404, "Interview not found")
    if user.role == Role.interviewer and iv.interviewer_id != user.id:
        raise HTTPException(404, "Interview not found")
    return iv


@router.get("/interviews")
def list_interviews(request: Request, tab: str = "upcoming", user: User = Depends(current_user),
                    db: Session = Depends(get_db)):
    now = datetime.now()
    q = select(Interview)
    if user.role == Role.interviewer:
        q = q.where(Interview.interviewer_id == user.id)
    if tab == "feedback":
        q = q.where(Interview.status == InterviewStatus.scheduled, Interview.end_at < now).order_by(Interview.start_at.desc())
    elif tab == "past":
        q = q.where(Interview.status != InterviewStatus.scheduled).order_by(Interview.start_at.desc())
    else:
        tab = "upcoming"
        q = q.where(Interview.status == InterviewStatus.scheduled, Interview.end_at >= now).order_by(Interview.start_at)
    interviews = db.scalars(q.limit(100)).all()

    grouped: dict[date, list[Interview]] = {}
    for iv in interviews:
        grouped.setdefault(iv.start_at.date(), []).append(iv)
    return render(request, "staff/interviews_list.html", {
        "grouped": grouped, "tab": tab, "active": "interviews",
    })


# ---------------------------------------------------------------- availability
@router.get("/interviews/availability")
def availability(request: Request, interviewer_id: int | None = None,
                 user: User = Depends(current_user), db: Session = Depends(get_db)):
    target = user
    if interviewer_id and user.role in (Role.admin, Role.recruiter):
        target = db.get(User, interviewer_id) or user
    slots = db.scalars(
        select(AvailabilitySlot).where(
            AvailabilitySlot.interviewer_id == target.id,
            AvailabilitySlot.start_at >= datetime.combine(date.today(), time.min),
        ).order_by(AvailabilitySlot.start_at)
    ).all()
    by_day: dict[date, list[AvailabilitySlot]] = {}
    for s in slots:
        by_day.setdefault(s.start_at.date(), []).append(s)
    people = (db.scalars(select(User).where(User.is_active.is_(True)).order_by(User.full_name)).all()
              if user.role in (Role.admin, Role.recruiter) else [])
    return render(request, "staff/availability.html", {
        "target": target, "by_day": by_day, "people": people, "active": "availability",
        "default_start": date.today() + timedelta(days=1),
        "default_end": date.today() + timedelta(days=14),
        "total": len(slots), "booked": sum(1 for s in slots if s.is_booked),
    })


@router.post("/interviews/availability/generate")
def generate_availability(
    request: Request,
    interviewer_id: int = Form(...),
    start_date: date = Form(...),
    end_date: date = Form(...),
    day_start: str = Form("10:00"),
    day_end: str = Form("17:00"),
    duration: int = Form(60),
    weekdays: list[int] = Form([0, 1, 2, 3, 4]),
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
):
    if interviewer_id != user.id and user.role not in (Role.admin, Role.recruiter):
        raise HTTPException(403, "You can only manage your own availability")
    target = db.get(User, interviewer_id)
    if not target:
        raise HTTPException(404, "User not found")
    try:
        ds, de = time.fromisoformat(day_start), time.fromisoformat(day_end)
        if de <= ds:
            raise SchedulingError("End time must be after start time.")
        n = generate_slots(db, target, start_date, end_date, ds, de, duration, set(weekdays))
        db.commit()
        flash(request, f"Added {n} new slot{'s' if n != 1 else ''} for {target.full_name}."
              if n else "No new slots were added (they already exist or are in the past).",
              "success" if n else "info")
    except (SchedulingError, ValueError) as exc:
        db.rollback()
        flash(request, str(exc), "error")
    return redirect(f"/interviews/availability?interviewer_id={interviewer_id}")


@router.post("/interviews/availability/{slot_id}/delete")
def delete_slot(slot_id: int, request: Request, user: User = Depends(current_user), db: Session = Depends(get_db)):
    slot = db.get(AvailabilitySlot, slot_id)
    if not slot:
        raise HTTPException(404, "Slot not found")
    if slot.interviewer_id != user.id and user.role not in (Role.admin, Role.recruiter):
        raise HTTPException(403, "Not allowed")
    if slot.is_booked:
        flash(request, "This slot is booked. Cancel the interview first.", "error")
    else:
        db.delete(slot)
        db.commit()
        flash(request, "Slot removed.")
    return redirect(f"/interviews/availability?interviewer_id={slot.interviewer_id}")


# ---------------------------------------------------------------- scheduling
@router.post("/applications/{app_id}/schedule")
async def schedule(app_id: int, request: Request, user: User = Depends(require_recruiter),
                   db: Session = Depends(get_db)):
    app = db.get(Application, app_id)
    if not app:
        raise HTTPException(404, "Application not found")
    form = await request.form()
    method = form.get("method", "auto")
    round_name = (form.get("round_name") or "Technical Round").strip()
    mode = InterviewMode(form.get("mode") or "video")
    interviewer_ids = [int(i) for i in form.getlist("interviewer_ids") if i]
    try:
        if method == "link":
            create_scheduling_request(db, app, interviewer_ids, round_name, mode)
            msg = "Self-scheduling link emailed. You'll get an email when the candidate picks a slot."
            link = None
        else:
            if method == "manual":
                slot = db.get(AvailabilitySlot, int(form.get("slot_id") or 0))
                if not slot:
                    raise SchedulingError("Please choose a slot.")
            else:
                if not interviewer_ids:
                    raise SchedulingError("Select at least one interviewer for auto-scheduling.")
                slot = find_earliest_slot(db, interviewer_ids)
                if not slot:
                    raise SchedulingError("No free slots found for the selected interviewers.")
            iv = book_slot(db, app, slot, round_name, mode, scheduled_by="auto" if method == "auto" else "recruiter",
                           location=(form.get("location") or "").strip() or None, actor=user)
            msg = (f"Interview booked with {iv.interviewer.full_name} on "
                   f"{iv.start_at:%a %d %b, %I:%M %p}. Calendar invites sent.")
            link = ("Open interview", f"/interviews/{iv.id}")
        db.commit()
        flash(request, msg, link=link)
    except SchedulingError as exc:
        db.rollback()
        flash(request, str(exc), "error")
    return redirect(f"/applications/{app.id}#interviews")


@router.get("/interviews/{interview_id}")
def interview_detail(interview_id: int, request: Request, user: User = Depends(current_user),
                     db: Session = Depends(get_db)):
    iv = _get_interview(db, interview_id, user)
    return render(request, "staff/interview_detail.html", {
        "iv": iv, "app": iv.application, "recommendations": RECOMMENDATIONS, "active": "interviews",
        "statuses": [InterviewStatus.completed, InterviewStatus.no_show],
    })


@router.post("/interviews/{interview_id}/feedback")
def submit_feedback(
    interview_id: int, request: Request, rating: int = Form(...), recommendation: str = Form(...),
    feedback_text: str = Form(...), status: str = Form("completed"),
    user: User = Depends(current_user), db: Session = Depends(get_db),
):
    iv = _get_interview(db, interview_id, user)
    if iv.status == InterviewStatus.cancelled:
        flash(request, "Cannot add feedback to a cancelled interview.", "error")
        return redirect(f"/interviews/{iv.id}")
    iv.feedback_rating = min(max(rating, 1), 5)
    iv.recommendation = recommendation
    iv.feedback_text = feedback_text.strip()
    iv.status = InterviewStatus(status) if status in ("completed", "no_show") else InterviewStatus.completed
    db.commit()
    if user.role in (Role.admin, Role.recruiter):
        flash(request, "Feedback saved.", link=(f"Decide on {iv.application.candidate.full_name.split()[0]}",
                                                f"/applications/{iv.application_id}#stage"))
    else:
        flash(request, "Feedback submitted. Thank you!", link=("Back to dashboard", "/dashboard"))
    return redirect(f"/interviews/{iv.id}")


@router.post("/interviews/{interview_id}/cancel")
def cancel(interview_id: int, request: Request, reason: str = Form(""),
           user: User = Depends(require_recruiter), db: Session = Depends(get_db)):
    iv = _get_interview(db, interview_id, user)
    if iv.status != InterviewStatus.scheduled:
        flash(request, "Only scheduled interviews can be cancelled.", "error")
    else:
        cancel_interview(db, iv, reason.strip() or None)
        db.commit()
        flash(request, "Interview cancelled; the slot is free again and the candidate was notified.")
    return redirect(f"/applications/{iv.application_id}#interviews")


@router.get("/interviews/{interview_id}/invite.ics")
def download_ics(interview_id: int, user: User = Depends(current_user), db: Session = Depends(get_db)):
    iv = _get_interview(db, interview_id, user)
    return Response(build_ics(iv), media_type="text/calendar",
                    headers={"Content-Disposition": f'attachment; filename="interview-{iv.id}.ics"'})
