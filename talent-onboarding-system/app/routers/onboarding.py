from __future__ import annotations

from fastapi import APIRouter, Depends, Form, HTTPException, Request
from fastapi.responses import FileResponse
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.config import settings
from app.database import get_db
from app.models import Onboarding, OnboardingStatus, OnboardingTask, TaskStatus, User
from app.security import require_recruiter
from app.services import files
from app.services.onboarding import FORMS, mask, review_task, tasks_by_category
from app.templating import flash, redirect, render

router = APIRouter(prefix="/onboarding", include_in_schema=False)


@router.get("")
def list_onboarding(request: Request, status: str = "", user: User = Depends(require_recruiter),
                    db: Session = Depends(get_db)):
    q = select(Onboarding).order_by(Onboarding.start_date)
    if status:
        q = q.where(Onboarding.status == OnboardingStatus(status))
    items = db.scalars(q).all()
    review_counts = dict(db.execute(
        select(OnboardingTask.onboarding_id, func.count())
        .where(OnboardingTask.status == TaskStatus.submitted)
        .group_by(OnboardingTask.onboarding_id)
    ).all())
    return render(request, "staff/onboarding_list.html", {
        "items": items, "status": status, "review_counts": review_counts, "active": "onboarding",
    })


@router.get("/{ob_id}")
def onboarding_detail(ob_id: int, request: Request, user: User = Depends(require_recruiter),
                      db: Session = Depends(get_db)):
    ob = db.get(Onboarding, ob_id)
    if not ob:
        raise HTTPException(404, "Onboarding record not found")
    return render(request, "staff/onboarding_detail.html", {
        "ob": ob, "app": ob.application, "cand": ob.application.candidate,
        "groups": tasks_by_category(ob), "forms": FORMS, "mask": mask,
        "portal_url": f"{settings.BASE_URL}/onboard/{ob.token}", "active": "onboarding",
    })


@router.post("/tasks/{task_id}/review")
def review(task_id: int, request: Request, decision: str = Form(...), comment: str = Form(""),
           user: User = Depends(require_recruiter), db: Session = Depends(get_db)):
    task = db.get(OnboardingTask, task_id)
    if not task:
        raise HTTPException(404, "Task not found")
    review_task(db, task, decision == "approve", comment.strip() or None)
    db.commit()
    verb = "approved" if decision == "approve" else ("reopened" if task.status == TaskStatus.pending else "sent back")
    flash(request, f"“{task.title}” {verb}.")
    return redirect(f"/onboarding/{task.onboarding_id}#task-{task.id}")


@router.get("/tasks/{task_id}/document")
def task_document(task_id: int, user: User = Depends(require_recruiter), db: Session = Depends(get_db)):
    task = db.get(OnboardingTask, task_id)
    if not task or not task.document_path:
        raise HTTPException(404, "Document not found")
    try:
        path = files.resolve(task.document_path)
    except FileNotFoundError:
        raise HTTPException(404, "Document file is missing")
    return FileResponse(path, media_type=files.media_type(path), filename=task.document_name or path.name,
                        content_disposition_type="inline")
