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

    return render(request, "staff/dashboard.html", {
        "kpis": kpis, "funnel": funnel, "funnel_max": funnel_max, "upcoming": upcoming,
        "activity": activity, "pending_reviews": pending_reviews, "needs_feedback": needs_feedback,
        "top_jobs": top_jobs, "active": "dashboard",
    })
