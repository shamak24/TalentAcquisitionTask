"""JSON REST API (documented at /docs). Staff endpoints use the same session cookie as the UI —
log in at /login first, then try them from Swagger UI."""
from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, ConfigDict
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import (
    Application,
    Interview,
    InterviewStatus,
    Job,
    JobStatus,
    Offer,
    Role,
    Stage,
    User,
)
from app.security import NotAuthenticated, current_user
from app.services.pipeline import TransitionError, move_stage
from app.services.scheduling import open_slots

router = APIRouter(prefix="/api", tags=["api"])


class Orm(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class JobOut(Orm):
    id: int
    title: str
    location: str
    employment_type: str
    experience: str | None
    status: JobStatus
    openings: int
    created_at: datetime


class CandidateOut(Orm):
    id: int
    full_name: str
    email: str
    phone: str | None


class ApplicationOut(Orm):
    id: int
    job_id: int
    stage: Stage
    source: str
    rating: int | None
    created_at: datetime
    candidate: CandidateOut


class InterviewOut(Orm):
    id: int
    application_id: int
    interviewer_id: int
    round_name: str
    start_at: datetime
    end_at: datetime
    status: InterviewStatus


class SlotOut(Orm):
    id: int
    interviewer_id: int
    start_at: datetime
    end_at: datetime


class StageChange(BaseModel):
    to_stage: Stage
    note: str | None = None
    notify: bool = True


class Stats(BaseModel):
    open_jobs: int
    applications_by_stage: dict[str, int]
    upcoming_interviews: int
    offers: dict[str, int]
    generated_at: datetime


def api_user(request: Request, db: Session = Depends(get_db)) -> User:
    try:
        return current_user(request, db)
    except NotAuthenticated:
        raise HTTPException(401, "Not authenticated — log in at /login first.")


@router.get("/jobs", response_model=list[JobOut], summary="List open positions (public)")
def api_jobs(db: Session = Depends(get_db)):
    return db.scalars(select(Job).where(Job.status == JobStatus.open).order_by(Job.created_at.desc())).all()


@router.get("/applications", response_model=list[ApplicationOut], summary="List applications")
def api_applications(stage: Stage | None = None, job_id: int | None = None,
                     limit: int = Query(50, le=200), user: User = Depends(api_user),
                     db: Session = Depends(get_db)):
    q = select(Application).order_by(Application.created_at.desc()).limit(limit)
    if stage:
        q = q.where(Application.stage == stage)
    if job_id:
        q = q.where(Application.job_id == job_id)
    return db.scalars(q).all()


@router.get("/applications/{app_id}", response_model=ApplicationOut)
def api_application(app_id: int, user: User = Depends(api_user), db: Session = Depends(get_db)):
    app = db.get(Application, app_id)
    if not app:
        raise HTTPException(404, "Application not found")
    return app


@router.post("/applications/{app_id}/stage", response_model=ApplicationOut, summary="Move application stage")
def api_move_stage(app_id: int, body: StageChange, user: User = Depends(api_user),
                   db: Session = Depends(get_db)):
    if user.role not in (Role.admin, Role.recruiter):
        raise HTTPException(403, "Recruiter or admin role required")
    app = db.get(Application, app_id)
    if not app:
        raise HTTPException(404, "Application not found")
    try:
        move_stage(db, app, body.to_stage, user, body.note, body.notify)
    except TransitionError as exc:
        raise HTTPException(400, str(exc))
    db.commit()
    return app


@router.get("/interviews", response_model=list[InterviewOut], summary="Upcoming interviews")
def api_interviews(user: User = Depends(api_user), db: Session = Depends(get_db)):
    return db.scalars(select(Interview).where(
        Interview.status == InterviewStatus.scheduled, Interview.start_at >= datetime.now()
    ).order_by(Interview.start_at)).all()


@router.get("/slots", response_model=list[SlotOut], summary="Open interviewer slots")
def api_slots(interviewer_id: list[int] | None = Query(None), user: User = Depends(api_user),
              db: Session = Depends(get_db)):
    return open_slots(db, interviewer_id)


@router.get("/stats", response_model=Stats, summary="Hiring funnel statistics")
def api_stats(user: User = Depends(api_user), db: Session = Depends(get_db)):
    by_stage = {s.value: c for s, c in db.execute(
        select(Application.stage, func.count()).group_by(Application.stage)).all()}
    offers = {s.value: c for s, c in db.execute(
        select(Offer.status, func.count()).group_by(Offer.status)).all()}
    return Stats(
        open_jobs=db.scalar(select(func.count()).select_from(Job).where(Job.status == JobStatus.open)),
        applications_by_stage=by_stage,
        upcoming_interviews=db.scalar(select(func.count()).select_from(Interview).where(
            Interview.status == InterviewStatus.scheduled, Interview.start_at >= datetime.now())),
        offers=offers,
        generated_at=datetime.now(),
    )

