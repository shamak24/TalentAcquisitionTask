"""Applicant-tracking pipeline: stage transitions + the automations they trigger."""
from __future__ import annotations

from sqlalchemy.orm import Session

from app.config import settings
from app.models import Application, Stage, StageHistory, User
from app.services.email import send_email

# Which stage moves are allowed from each stage.
ALLOWED_TRANSITIONS: dict[Stage, set[Stage]] = {
    Stage.applied: {Stage.screening, Stage.interview, Stage.rejected, Stage.withdrawn},
    Stage.screening: {Stage.interview, Stage.applied, Stage.rejected, Stage.withdrawn},
    Stage.interview: {Stage.offer, Stage.screening, Stage.rejected, Stage.withdrawn},
    Stage.offer: {Stage.hired, Stage.interview, Stage.rejected, Stage.withdrawn},
    Stage.hired: set(),
    Stage.rejected: {Stage.applied, Stage.screening},  # re-open
    Stage.withdrawn: {Stage.applied, Stage.screening},
}


class TransitionError(ValueError):
    pass


def record_history(
    db: Session, app: Application, from_stage: Stage | None, to_stage: Stage,
    user: User | None = None, note: str | None = None,
) -> None:
    db.add(
        StageHistory(
            application_id=app.id,
            from_stage=from_stage.value if from_stage else None,
            to_stage=to_stage.value,
            changed_by_id=user.id if user else None,
            note=note,
        )
    )


def move_stage(
    db: Session,
    app: Application,
    to_stage: Stage,
    user: User | None = None,
    note: str | None = None,
    notify: bool = True,
    force: bool = False,
) -> None:
    """Move an application to a new stage, write history and fire stage emails."""
    from_stage = app.stage
    if from_stage == to_stage:
        return
    if not force and to_stage not in ALLOWED_TRANSITIONS[from_stage]:
        raise TransitionError(
            f"Cannot move from {from_stage.value} to {to_stage.value}."
        )
    app.stage = to_stage
    record_history(db, app, from_stage, to_stage, user, note)

    if not notify:
        return
    cand = app.candidate
    ctx = {"candidate": cand, "job": app.job, "app": app,
           "track_url": f"{settings.BASE_URL}/track/{app.token}"}
    if to_stage == Stage.screening:
        send_email(db, cand.email, f"Your application for {app.job.title} is under review",
                   "stage_screening.html", ctx, category="pipeline")
    elif to_stage == Stage.rejected:
        send_email(db, cand.email, f"Update on your application — {app.job.title}",
                   "stage_rejected.html", ctx, category="pipeline")
