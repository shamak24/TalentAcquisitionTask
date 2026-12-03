from __future__ import annotations

from fastapi import APIRouter, Depends, Form, HTTPException, Request
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import PIPELINE_STAGES, Application, Department, Job, JobStatus, Role, User
from app.security import current_user, require_recruiter
from app.templating import flash, redirect, render

router = APIRouter(prefix="/jobs", include_in_schema=False)

EMPLOYMENT_TYPES = ["Full-time", "Part-time", "Contract", "Internship"]


def _form_context(db: Session) -> dict:
    return {
        "departments": db.scalars(select(Department).order_by(Department.name)).all(),
        "managers": db.scalars(select(User).where(User.is_active.is_(True)).order_by(User.full_name)).all(),
        "employment_types": EMPLOYMENT_TYPES,
        "statuses": list(JobStatus),
        "active": "jobs",
    }


def _num(v: str | None):
    v = (v or "").replace(",", "").strip()
    return float(v) if v else None


@router.get("")
def list_jobs(request: Request, status: str = "", q: str = "",
              user: User = Depends(current_user), db: Session = Depends(get_db)):
    query = (
        select(Job, func.count(Application.id))
        .outerjoin(Application, Application.job_id == Job.id)
        .group_by(Job.id)
        .order_by(Job.created_at.desc())
    )
    if status:
        query = query.where(Job.status == JobStatus(status))
    if q:
        like = f"%{q}%"
        query = query.where(or_(Job.title.like(like), Job.location.like(like)))
    rows = db.execute(query).all()
    counts = {k.value: v for k, v in db.execute(select(Job.status, func.count()).group_by(Job.status)).all()}
    return render(request, "staff/jobs_list.html", {
        "rows": rows, "status": status, "q": q, "counts": counts, "active": "jobs",
    })


@router.get("/new")
def new_job(request: Request, user: User = Depends(require_recruiter), db: Session = Depends(get_db)):
    return render(request, "staff/job_form.html", {**_form_context(db), "job": None})


def _apply_form(job: Job, form) -> None:
    job.title = form["title"].strip()
    job.department_id = int(form["department_id"]) if form.get("department_id") else None
    job.location = form["location"].strip()
    job.employment_type = form.get("employment_type") or "Full-time"
    job.experience = form.get("experience", "").strip() or None
    job.salary_min = _num(form.get("salary_min"))
    job.salary_max = _num(form.get("salary_max"))
    job.openings = int(form.get("openings") or 1)
    job.description = form["description"].strip()
    job.requirements = form.get("requirements", "").strip() or None
    job.status = JobStatus(form.get("status") or "draft")
    job.hiring_manager_id = int(form["hiring_manager_id"]) if form.get("hiring_manager_id") else None


def _validate(form) -> str | None:
    for key, label in (("title", "Title"), ("location", "Location"), ("description", "Description")):
        if not (form.get(key) or "").strip():
            return f"{label} is required."
    try:
        lo, hi = _num(form.get("salary_min")), _num(form.get("salary_max"))
    except ValueError:
        return "Salary must be a number."
    if lo and hi and lo > hi:
        return "Minimum salary cannot exceed maximum salary."
    return None


@router.post("/new")
async def create_job(request: Request, user: User = Depends(require_recruiter), db: Session = Depends(get_db)):
    form = await request.form()
    if err := _validate(form):
        return render(request, "staff/job_form.html",
                      {**_form_context(db), "job": None, "form": form, "error": err}, status_code=400)
    job = Job(created_by_id=user.id)
    _apply_form(job, form)
    db.add(job)
    db.commit()
    if job.status == JobStatus.open:
        flash(request, f"“{job.title}” is live on your careers site.", link=("View it", f"/careers/{job.id}"))
    else:
        flash(request, f"“{job.title}” saved as a draft. Publish it when you're ready.")
    return redirect(f"/jobs/{job.id}")


@router.get("/{job_id}")
def job_detail(job_id: int, request: Request, user: User = Depends(current_user), db: Session = Depends(get_db)):
    job = db.get(Job, job_id)
    if not job:
        raise HTTPException(404, "Job not found")
    columns = {s: [] for s in PIPELINE_STAGES}
    closed: list[Application] = []
    for app in sorted(job.applications, key=lambda a: a.created_at, reverse=True):
        (columns[app.stage] if app.stage in columns else closed).append(app)
    return render(request, "staff/job_detail.html", {
        "job": job, "columns": columns, "closed": closed, "active": "jobs",
        "can_edit": user.role in (Role.admin, Role.recruiter),
    })


@router.get("/{job_id}/edit")
def edit_job(job_id: int, request: Request, user: User = Depends(require_recruiter), db: Session = Depends(get_db)):
    job = db.get(Job, job_id)
    if not job:
        raise HTTPException(404, "Job not found")
    return render(request, "staff/job_form.html", {**_form_context(db), "job": job})


@router.post("/{job_id}/edit")
async def update_job(job_id: int, request: Request, user: User = Depends(require_recruiter),
                     db: Session = Depends(get_db)):
    job = db.get(Job, job_id)
    if not job:
        raise HTTPException(404, "Job not found")
    form = await request.form()
    if err := _validate(form):
        return render(request, "staff/job_form.html",
                      {**_form_context(db), "job": job, "form": form, "error": err}, status_code=400)
    _apply_form(job, form)
    db.commit()
    flash(request, "Job updated.")
    return redirect(f"/jobs/{job.id}")


@router.post("/{job_id}/status")
def set_status(job_id: int, request: Request, status: str = Form(...),
               user: User = Depends(require_recruiter), db: Session = Depends(get_db)):
    job = db.get(Job, job_id)
    if not job:
        raise HTTPException(404, "Job not found")
    job.status = JobStatus(status)
    db.commit()
    if job.status == JobStatus.open:
        flash(request, "Job published. It now appears on the careers site.", link=("View it", f"/careers/{job.id}"))
    else:
        flash(request, f"Job is now {job.status.value}. It no longer appears on the careers site.")
    return redirect(f"/jobs/{job.id}")

