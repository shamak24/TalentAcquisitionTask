"""Automated interview scheduling.

* Interviewers publish availability slots (bulk-generated from working hours).
* Recruiters can (a) auto-book the earliest free slot across a pool of interviewers,
  (b) hand-pick a slot, or (c) send the candidate a self-scheduling link.
* Every booking sends .ics calendar invites to the candidate and the interviewer.
* A background job sends reminders 24h before each interview.
"""
from __future__ import annotations

from collections import OrderedDict
from datetime import date, datetime, time, timedelta

from sqlalchemy import and_, select
from sqlalchemy.orm import Session

from app.config import settings
from app.models import (
    Application,
    AvailabilitySlot,
    Interview,
    InterviewMode,
    InterviewStatus,
    SchedulingRequest,
    Stage,
    User,
)
from app.services.email import send_email
from app.services.pipeline import move_stage

MIN_LEAD_TIME = timedelta(hours=2)  # never book a slot that starts sooner than this


class SchedulingError(ValueError):
    pass


# ---------------------------------------------------------------- availability
def generate_slots(
    db: Session,
    interviewer: User,
    start_date: date,
    end_date: date,
    day_start: time,
    day_end: time,
    duration_minutes: int = 60,
    weekdays: set[int] | None = None,
) -> int:
    """Create back-to-back slots between day_start and day_end for every selected weekday.
    Slots that overlap an existing slot of the same interviewer are skipped. Returns count."""
    if end_date < start_date:
        raise SchedulingError("End date must be on or after start date.")
    if (end_date - start_date).days > 60:
        raise SchedulingError("Please generate at most 60 days of availability at a time.")
    if duration_minutes < 15:
        raise SchedulingError("Slot duration must be at least 15 minutes.")
    weekdays = weekdays if weekdays is not None else {0, 1, 2, 3, 4}
    step = timedelta(minutes=duration_minutes)

    existing = db.scalars(
        select(AvailabilitySlot).where(
            AvailabilitySlot.interviewer_id == interviewer.id,
            AvailabilitySlot.start_at >= datetime.combine(start_date, time.min),
            AvailabilitySlot.start_at <= datetime.combine(end_date, time.max),
        )
    ).all()

    created = 0
    day = start_date
    while day <= end_date:
        if day.weekday() in weekdays:
            cursor = datetime.combine(day, day_start)
            limit = datetime.combine(day, day_end)
            while cursor + step <= limit:
                end = cursor + step
                overlaps = any(s.start_at < end and cursor < s.end_at for s in existing)
                if not overlaps and cursor > datetime.now():
                    slot = AvailabilitySlot(interviewer_id=interviewer.id, start_at=cursor, end_at=end)
                    db.add(slot)
                    existing.append(slot)
                    created += 1
                cursor = end
        day += timedelta(days=1)
    return created


def open_slots(db: Session, interviewer_ids: list[int] | None = None, limit: int = 200) -> list[AvailabilitySlot]:
    q = select(AvailabilitySlot).where(
        AvailabilitySlot.is_booked.is_(False),
        AvailabilitySlot.start_at >= datetime.now() + MIN_LEAD_TIME,
    )
    if interviewer_ids:
        q = q.where(AvailabilitySlot.interviewer_id.in_(interviewer_ids))
    return list(db.scalars(q.order_by(AvailabilitySlot.start_at).limit(limit)).all())


def find_earliest_slot(db: Session, interviewer_ids: list[int]) -> AvailabilitySlot | None:
    slots = open_slots(db, interviewer_ids, limit=1)
    return slots[0] if slots else None


def group_slots_by_day(slots: list[AvailabilitySlot]) -> "OrderedDict[date, list[AvailabilitySlot]]":
    """Group slots by date and collapse identical start times across interviewers
    (the candidate just picks a time; we assign an interviewer)."""
    grouped: OrderedDict[date, list[AvailabilitySlot]] = OrderedDict()
    seen: set[datetime] = set()
    for s in slots:
        if s.start_at in seen:
            continue
        seen.add(s.start_at)
        grouped.setdefault(s.start_at.date(), []).append(s)
    return grouped


# ---------------------------------------------------------------- booking
def _has_conflict(db: Session, app: Application, start: datetime, end: datetime) -> bool:
    """Candidate can't have two interviews overlapping."""
    clash = db.scalar(
        select(Interview.id).where(
            Interview.application_id == app.id,
            Interview.status == InterviewStatus.scheduled,
            and_(Interview.start_at < end, start < Interview.end_at),
        )
    )
    return clash is not None


def book_slot(
    db: Session,
    app: Application,
    slot: AvailabilitySlot,
    round_name: str,
    mode: InterviewMode,
    scheduled_by: str,
    location: str | None = None,
    actor: User | None = None,
) -> Interview:
    # Lock the slot row so two concurrent bookings can't take the same slot (MySQL row lock).
    slot = db.scalars(
        select(AvailabilitySlot).where(AvailabilitySlot.id == slot.id).with_for_update()
    ).one()
    if slot.is_booked:
        raise SchedulingError("That slot was just booked by someone else. Please pick another.")
    if slot.start_at < datetime.now():
        raise SchedulingError("That slot is in the past.")
    if _has_conflict(db, app, slot.start_at, slot.end_at):
        raise SchedulingError("The candidate already has an interview at that time.")

    if not location:
        if mode == InterviewMode.video:
            location = f"https://meet.jit.si/{settings.APP_NAME.lower()}-{app.token[:10]}-{slot.id}"
        elif mode == InterviewMode.onsite:
            location = settings.COMPANY_ADDRESS
        else:
            location = f"We will call you on {app.candidate.phone or 'your registered number'}"

    slot.is_booked = True
    interview = Interview(
        application_id=app.id,
        interviewer_id=slot.interviewer_id,
        slot_id=slot.id,
        round_name=round_name,
        start_at=slot.start_at,
        end_at=slot.end_at,
        mode=mode,
        location=location,
        scheduled_by=scheduled_by,
    )
    db.add(interview)
    db.flush()
    db.refresh(interview)

    if app.stage in (Stage.applied, Stage.screening):
        move_stage(db, app, Stage.interview, actor, note=f"{round_name} scheduled", notify=False)

    send_invites(db, interview)
    return interview


def cancel_interview(db: Session, interview: Interview, reason: str | None = None) -> None:
    interview.status = InterviewStatus.cancelled
    if interview.slot_id:
        slot = db.get(AvailabilitySlot, interview.slot_id)
        if slot:
            slot.is_booked = False
    cand = interview.application.candidate
    ctx = {"interview": interview, "candidate": cand, "reason": reason}
    send_email(db, cand.email, f"Interview cancelled — {interview.application.job.title}",
               "interview_cancelled.html", ctx, category="interview")


# ---------------------------------------------------------------- self-scheduling
def create_scheduling_request(
    db: Session, app: Application, interviewer_ids: list[int], round_name: str, mode: InterviewMode
) -> SchedulingRequest:
    if not interviewer_ids:
        raise SchedulingError("Select at least one interviewer.")
    if not open_slots(db, interviewer_ids, limit=1):
        raise SchedulingError(
            "The selected interviewers have no open slots. Ask them to add availability first."
        )
    req = SchedulingRequest(
        application_id=app.id, interviewer_ids=interviewer_ids, round_name=round_name, mode=mode
    )
    db.add(req)
    db.flush()
    if app.stage in (Stage.applied, Stage.screening):
        move_stage(db, app, Stage.interview, None, note="Self-scheduling link sent", notify=False)
    send_email(
        db, app.candidate.email, f"Schedule your {round_name} — {app.job.title}",
        "schedule_invite.html",
        {"candidate": app.candidate, "job": app.job, "req": req,
         "url": f"{settings.BASE_URL}/schedule/{req.token}"},
        category="interview",
    )
    return req


# ---------------------------------------------------------------- invites & reminders
def _ics_escape(text: str) -> str:
    return text.replace("\\", "\\\\").replace(",", "\\,").replace(";", "\\;").replace("\n", "\\n")


def build_ics(interview: Interview) -> bytes:
    fmt = "%Y%m%dT%H%M%S"
    app = interview.application
    summary = f"{interview.round_name}: {app.candidate.full_name} — {app.job.title}"
    desc = (
        f"Interview for {app.job.title} at {settings.COMPANY_NAME}.\n"
        f"Interviewer: {interview.interviewer.full_name}\nMode: {interview.mode.value}\n"
        f"Location/Link: {interview.location}"
    )
    lines = [
        "BEGIN:VCALENDAR",
        "VERSION:2.0",
        f"PRODID:-//{settings.APP_NAME}//ATS//EN",
        "METHOD:REQUEST",
        "BEGIN:VEVENT",
        f"UID:interview-{interview.id}@{settings.APP_NAME.lower()}",
        f"DTSTAMP:{datetime.now().strftime(fmt)}",
        f"DTSTART:{interview.start_at.strftime(fmt)}",
        f"DTEND:{interview.end_at.strftime(fmt)}",
        f"SUMMARY:{_ics_escape(summary)}",
        f"DESCRIPTION:{_ics_escape(desc)}",
        f"LOCATION:{_ics_escape(interview.location or '')}",
        f"ORGANIZER;CN={_ics_escape(settings.COMPANY_NAME)}:mailto:{settings.MAIL_FROM}",
        f"ATTENDEE;CN={_ics_escape(app.candidate.full_name)};RSVP=TRUE:mailto:{app.candidate.email}",
        f"ATTENDEE;CN={_ics_escape(interview.interviewer.full_name)};RSVP=TRUE:mailto:{interview.interviewer.email}",
        "STATUS:CONFIRMED" if interview.status == InterviewStatus.scheduled else "STATUS:CANCELLED",
        "BEGIN:VALARM",
        "TRIGGER:-PT30M",
        "ACTION:DISPLAY",
        "DESCRIPTION:Interview reminder",
        "END:VALARM",
        "END:VEVENT",
        "END:VCALENDAR",
    ]
    return ("\r\n".join(lines) + "\r\n").encode()


def send_invites(db: Session, interview: Interview) -> None:
    app = interview.application
    ics = ("interview.ics", build_ics(interview), "text/calendar")
    ctx = {"interview": interview, "candidate": app.candidate, "job": app.job, "app": app,
           "track_url": f"{settings.BASE_URL}/track/{app.token}"}
    send_email(db, app.candidate.email,
               f"Interview confirmed: {interview.round_name} — {app.job.title}",
               "interview_candidate.html", ctx, category="interview", attachment=ics)
    send_email(db, interview.interviewer.email,
               f"New interview: {app.candidate.full_name} ({app.job.title})",
               "interview_interviewer.html",
               {**ctx, "app_url": f"{settings.BASE_URL}/applications/{app.id}"},
               category="interview", attachment=ics)


def send_due_reminders(db: Session) -> int:
    now = datetime.now()
    due = db.scalars(
        select(Interview).where(
            Interview.status == InterviewStatus.scheduled,
            Interview.reminder_sent.is_(False),
            Interview.start_at > now,
            Interview.start_at <= now + timedelta(hours=24),
        )
    ).all()
    for iv in due:
        app = iv.application
        ctx = {"interview": iv, "candidate": app.candidate, "job": app.job}
        send_email(db, app.candidate.email, f"Reminder: your interview is on {iv.start_at:%d %b, %I:%M %p}",
                   "interview_reminder.html", ctx, category="reminder")
        send_email(db, iv.interviewer.email, f"Reminder: interview with {app.candidate.full_name}",
                   "interview_reminder.html", {**ctx, "for_interviewer": True}, category="reminder")
        iv.reminder_sent = True
    return len(due)
