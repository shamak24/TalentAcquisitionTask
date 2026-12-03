"""Paperless onboarding: checklist generation, document/form submission, HR review."""
from __future__ import annotations

from datetime import date, datetime, timedelta

from sqlalchemy.orm import Session

from app.config import settings
from app.models import (
    Application,
    Onboarding,
    OnboardingStatus,
    OnboardingTask,
    TaskStatus,
    TaskType,
)
from app.services.email import send_email

# Form schemas rendered on the new-hire portal: key -> list of (name, label, input type, required)
FORMS: dict[str, dict] = {
    "personal": {
        "title": "Personal details",
        "fields": [
            ("date_of_birth", "Date of birth", "date", True),
            ("gender", "Gender", "select:Female,Male,Non-binary,Prefer not to say", True),
            ("marital_status", "Marital status", "select:Single,Married,Other", False),
            ("blood_group", "Blood group", "select:A+,A-,B+,B-,AB+,AB-,O+,O-", False),
            ("current_address", "Current address", "textarea", True),
            ("permanent_address", "Permanent address", "textarea", False),
            ("pan_number", "PAN number", "text", True),
        ],
    },
    "bank": {
        "title": "Bank account for salary",
        "fields": [
            ("account_holder", "Account holder name", "text", True),
            ("bank_name", "Bank name", "text", True),
            ("account_number", "Account number", "text", True),
            ("ifsc", "IFSC code", "text", True),
        ],
    },
    "emergency": {
        "title": "Emergency contact",
        "fields": [
            ("contact_name", "Contact name", "text", True),
            ("relationship", "Relationship", "text", True),
            ("contact_phone", "Phone number", "tel", True),
        ],
    },
}

SENSITIVE_FIELDS = {"account_number", "pan_number"}

# (title, description, category, type, form_key, days relative to start date)
DEFAULT_TASKS: list[tuple[str, str, str, TaskType, str | None, int]] = [
    ("Personal details", "Tell us a bit about yourself for our HR records.",
     "Personal information", TaskType.form, "personal", -10),
    ("Emergency contact", "Someone we can reach in case of an emergency.",
     "Personal information", TaskType.form, "emergency", -10),
    ("Bank account details", "Where we should credit your salary.",
     "Payroll", TaskType.form, "bank", -7),
    ("Government photo ID", "Aadhaar / Passport / Driving licence (PDF or image).",
     "Documents", TaskType.document, None, -7),
    ("PAN card", "A clear scan of your PAN card.", "Documents", TaskType.document, None, -7),
    ("Highest education certificate", "Degree certificate or provisional certificate.",
     "Documents", TaskType.document, None, -7),
    ("Relieving letter / last payslip", "From your most recent employer (if applicable).",
     "Documents", TaskType.document, None, -5),
    ("Passport-size photograph", "Used for your employee ID card.", "Documents", TaskType.document, None, -5),
    ("Code of conduct", "Read and acknowledge the employee code of conduct.",
     "Policies", TaskType.acknowledge, None, -3),
    ("IT & information-security policy", "Read and acknowledge acceptable-use and data-protection rules.",
     "Policies", TaskType.acknowledge, None, -3),
    ("Create email & system accounts", "IT: provision corporate email, SSO and Slack.",
     "IT setup (HR)", TaskType.hr, None, -2),
    ("Ship / allocate laptop", "IT: prepare and assign laptop and accessories.",
     "IT setup (HR)", TaskType.hr, None, -2),
    ("Add to payroll", "HR: register employee in payroll system.", "Payroll", TaskType.hr, None, -1),
    ("Day-1 orientation scheduled", "HR: schedule welcome session and assign onboarding buddy.",
     "Day 1", TaskType.hr, None, -1),
]

POLICY_TEXT = {
    "Code of conduct": (
        "We act with integrity, treat colleagues with respect, avoid conflicts of interest, protect "
        "company assets, and report concerns without fear of retaliation. Harassment and "
        "discrimination of any kind are not tolerated."
    ),
    "IT & information-security policy": (
        "Company systems are for business use. Keep credentials private, enable MFA, lock your "
        "screen when away, never share confidential data outside approved tools, and report "
        "suspected security incidents to it-security immediately."
    ),
}


class OnboardingError(ValueError):
    pass


def create_onboarding(db: Session, app: Application, start_date: date) -> Onboarding:
    if app.onboarding:
        return app.onboarding
    ob = Onboarding(application=app, start_date=start_date)  # sets app.onboarding in-session too
    db.add(ob)
    db.flush()
    ob.employee_id = f"EMP{start_date:%y}{ob.id:04d}"
    for i, (title, desc, cat, ttype, form_key, offset) in enumerate(DEFAULT_TASKS):
        due = start_date + timedelta(days=offset)
        db.add(OnboardingTask(
            onboarding_id=ob.id, title=title, description=desc, category=cat, task_type=ttype,
            form_key=form_key, sort_order=i, due_date=max(due, date.today()),
        ))
    db.flush()
    db.refresh(ob)
    return ob


def tasks_by_category(ob: Onboarding) -> dict[str, list[OnboardingTask]]:
    grouped: dict[str, list[OnboardingTask]] = {}
    for t in ob.tasks:
        grouped.setdefault(t.category, []).append(t)
    return grouped


def mask(key: str, value: str) -> str:
    if key in SENSITIVE_FIELDS and value and len(value) > 4:
        return "•" * (len(value) - 4) + value[-4:]
    return value


def _ensure_editable(task: OnboardingTask) -> None:
    if task.status == TaskStatus.approved:
        raise OnboardingError("This item has already been approved.")
    if task.task_type == TaskType.hr:
        raise OnboardingError("This item is handled by HR.")


def submit_form(task: OnboardingTask, data: dict[str, str]) -> None:
    _ensure_editable(task)
    schema = FORMS.get(task.form_key or "")
    if not schema:
        raise OnboardingError("Unknown form.")
    clean: dict[str, str] = {}
    for name, label, _type, required in schema["fields"]:
        value = (data.get(name) or "").strip()
        if required and not value:
            raise OnboardingError(f"“{label}” is required.")
        clean[name] = value[:500]
    task.form_data = clean
    _mark_submitted(task)


def submit_document(task: OnboardingTask, stored_path: str, original_name: str) -> None:
    _ensure_editable(task)
    task.document_path = stored_path
    task.document_name = original_name
    _mark_submitted(task)


def acknowledge(task: OnboardingTask) -> None:
    _ensure_editable(task)
    task.form_data = {"acknowledged_at": datetime.now().isoformat(timespec="seconds")}
    # Acknowledgements need no HR review.
    task.status = TaskStatus.approved
    task.submitted_at = task.completed_at = datetime.now()


def _mark_submitted(task: OnboardingTask) -> None:
    task.status = TaskStatus.submitted
    task.submitted_at = datetime.now()
    task.reviewer_comment = None


def review_task(db: Session, task: OnboardingTask, approve: bool, comment: str | None) -> None:
    ob = task.onboarding
    if approve:
        task.status = TaskStatus.approved
        task.completed_at = datetime.now()
        task.reviewer_comment = comment or None
    else:
        if task.task_type == TaskType.hr:
            task.status = TaskStatus.pending
            task.completed_at = None
        else:
            task.status = TaskStatus.rejected
            task.reviewer_comment = comment or "Please re-submit."
            cand = ob.application.candidate
            send_email(db, cand.email, f"Action needed on your onboarding: {task.title}",
                       "onboarding_task_rejected.html",
                       {"candidate": cand, "task": task,
                        "url": f"{settings.BASE_URL}/onboard/{ob.token}"},
                       category="onboarding")
    refresh_status(db, ob)


def refresh_status(db: Session, ob: Onboarding) -> None:
    all_done = ob.tasks and all(t.status == TaskStatus.approved for t in ob.tasks)
    if all_done and ob.status != OnboardingStatus.completed:
        ob.status = OnboardingStatus.completed
        ob.completed_at = datetime.now()
        cand = ob.application.candidate
        send_email(db, cand.email, f"You're all set for Day 1 at {settings.COMPANY_NAME}!",
                   "onboarding_complete.html", {"candidate": cand, "onboarding": ob},
                   category="onboarding")
    elif not all_done and ob.status == OnboardingStatus.completed:
        ob.status = OnboardingStatus.in_progress
        ob.completed_at = None
