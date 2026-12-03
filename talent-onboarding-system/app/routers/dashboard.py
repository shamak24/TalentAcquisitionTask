from __future__ import annotations

from datetime import datetime, timedelta

from fastapi import APIRouter, Depends, Request
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import (
    ACTIVE_STAGES,
    PIPELINE_STAGES,
    Application,
    Interview,
    InterviewStatus,
    Job,
    JobStatus,
    Offer,
    OfferStatus,
    Onboarding,
    OnboardingStatus,
    OnboardingTask,
    Role,
    Stage,
    StageHistory,
    TaskStatus,
    User,
)
from app.security import current_user
from app.templating import render

router = APIRouter(include_in_schema=False)


@router.get("/dashboard")
def dashboard(request: Request, user: User = Depends(current_user), db: Session = Depends(get_db)):
    now = datetime.now()
    week_end = now + timedelta(days=7)

    stage_counts = dict(
        db.execute(select(Application.stage, func.count()).group_by(Application.stage)).all()
    )
    funnel = [(s, stage_counts.get(s, 0)) for s in PIPELINE_STAGES]
    funnel_max = max([c for _, c in funnel] + [1])

    iv_q = select(Interview).where(
        Interview.status == InterviewStatus.scheduled, Interview.start_at >= now
    )
    if user.role == Role.interviewer:
        iv_q = iv_q.where(Interview.interviewer_id == user.id)
    upcoming = db.scalars(iv_q.order_by(Interview.start_at).limit(6)).all()

    kpis = {
        "open_jobs": db.scalar(select(func.count()).select_from(Job).where(Job.status == JobStatus.open)),
        "active_candidates": db.scalar(
            select(func.count()).select_from(Application).where(Application.stage.in_(ACTIVE_STAGES))
        ),
        "interviews_week": db.scalar(
            select(func.count()).select_from(Interview).where(
                Interview.status == InterviewStatus.scheduled,
                Interview.start_at.between(now, week_end),
            )
        ),
        "offers_pending": db.scalar(
            select(func.count()).select_from(Offer).where(Offer.status == OfferStatus.sent)
        ),
        "onboarding": db.scalar(
            select(func.count()).select_from(Onboarding).where(
                Onboarding.status == OnboardingStatus.in_progress
            )
        ),
        "hired_30d": db.scalar(
            select(func.count()).select_from(StageHistory).where(
                StageHistory.to_stage == Stage.hired.value,
                StageHistory.created_at >= now - timedelta(days=30),
            )
        ),
    }

    offers_total = db.scalar(select(func.count()).select_from(Offer).where(
        Offer.status.in_([OfferStatus.accepted, OfferStatus.declined])))
    offers_accepted = db.scalar(select(func.count()).select_from(Offer).where(
        Offer.status == OfferStatus.accepted))
    kpis["acceptance_rate"] = round(offers_accepted * 100 / offers_total) if offers_total else None

    activity = db.scalars(select(StageHistory).order_by(StageHistory.created_at.desc(),
                                                        StageHistory.id.desc()).limit(8)).all()
    pending_reviews = db.scalar(
        select(func.count()).select_from(OnboardingTask).where(OnboardingTask.status == TaskStatus.submitted)
    )
    needs_feedback = db.scalars(
        select(Interview).where(
            Interview.status == InterviewStatus.scheduled,
            Interview.end_at < now,
            *( [Interview.interviewer_id == user.id] if user.role == Role.interviewer else [] ),
        ).order_by(Interview.start_at.desc()).limit(5)
    ).all()

    top_jobs = db.execute(
        select(Job, func.count(Application.id))
        .outerjoin(Application, Application.job_id == Job.id)
        .where(Job.status == JobStatus.open)
        .group_by(Job.id)
        .order_by(func.count(Application.id).desc())
        .limit(5)
    ).all()

    # ------------------------------------------------ "Needs your attention" queue
    todos = []
    feedback_count = db.scalar(
        select(func.count()).select_from(Interview).where(
            Interview.status == InterviewStatus.scheduled, Interview.end_at < now,
            *([Interview.interviewer_id == user.id] if user.role == Role.interviewer else []),
        )
    )
    if feedback_count:
        todos.append(("message-square", feedback_count, "interview" + ("s need" if feedback_count != 1 else " needs")
                      + " feedback", "/interviews/" + str(needs_feedback[0].id) if feedback_count == 1 else "/interviews",
                      "Add feedback"))
    total_jobs = db.scalar(select(func.count()).select_from(Job))
    if user.role in (Role.admin, Role.recruiter):
        new_apps = stage_counts.get(Stage.applied, 0)
        if new_apps:
            todos.insert(0, ("inbox", new_apps, "new application" + ("s" if new_apps != 1 else "") + " to review",
                             "/applications?stage=applied", "Review"))
        pipeline_apps = db.scalars(select(Application).where(
            Application.stage.in_([Stage.screening, Stage.interview]))).all()
        unscheduled = ready = 0
        for a in pipeline_apps:
            has_upcoming = any(iv.status == InterviewStatus.scheduled for iv in a.interviews)
            if a.stage == Stage.screening and not has_upcoming:
                unscheduled += 1
            elif a.stage == Stage.interview and not has_upcoming and any(
                    iv.status == InterviewStatus.completed for iv in a.interviews):
                ready += 1
        if unscheduled:
            todos.append(("calendar-plus", unscheduled, "shortlisted candidate" + ("s" if unscheduled != 1 else "")
                          + " without an interview", "/applications?stage=screening", "Schedule"))
        if ready:
            todos.append(("scale", ready, "candidate" + ("s" if ready != 1 else "") + " ready for a hiring decision",
                          "/applications?stage=interview", "Decide"))
        drafts = db.scalar(select(func.count()).select_from(Offer).where(Offer.status == OfferStatus.draft))
        if drafts:
            todos.append(("send", drafts, "offer draft" + ("s" if drafts != 1 else "") + " not sent yet",
                          "/offers?status=draft", "Send"))
        expiring = db.scalar(select(func.count()).select_from(Offer).where(
            Offer.status == OfferStatus.sent, Offer.expiry_date <= (now + timedelta(days=3)).date()))
        if expiring:
            todos.append(("hourglass", expiring, "sent offer" + ("s" if expiring != 1 else "") + " expiring within 3 days",
                          "/offers?status=sent", "Follow up"))
        if pending_reviews:
            todos.append(("file-check", pending_reviews, "onboarding document" + ("s" if pending_reviews != 1 else "")
                          + " to review", "/onboarding", "Review"))

    return render(request, "staff/dashboard.html", {
        "todos": todos, "total_jobs": total_jobs,
        "kpis": kpis, "funnel": funnel, "funnel_max": funnel_max, "upcoming": upcoming,
        "activity": activity, "pending_reviews": pending_reviews, "needs_feedback": needs_feedback,
        "top_jobs": top_jobs, "active": "dashboard",
    })
