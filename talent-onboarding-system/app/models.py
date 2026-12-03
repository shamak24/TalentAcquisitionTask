"""ORM models — maps 1:1 to the MySQL schema in sql/schema.sql."""
from __future__ import annotations

import enum
import secrets
from datetime import date, datetime

from sqlalchemy import (
    JSON,
    Boolean,
    Date,
    DateTime,
    Enum,
    ForeignKey,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base


def new_token() -> str:
    return secrets.token_urlsafe(32)


# ---------------------------------------------------------------- enums
class Role(str, enum.Enum):
    admin = "admin"
    recruiter = "recruiter"
    interviewer = "interviewer"


class JobStatus(str, enum.Enum):
    draft = "draft"
    open = "open"
    closed = "closed"


class Stage(str, enum.Enum):
    applied = "applied"
    screening = "screening"
    interview = "interview"
    offer = "offer"
    hired = "hired"
    rejected = "rejected"
    withdrawn = "withdrawn"


ACTIVE_STAGES = [Stage.applied, Stage.screening, Stage.interview, Stage.offer]
PIPELINE_STAGES = [Stage.applied, Stage.screening, Stage.interview, Stage.offer, Stage.hired]


class InterviewStatus(str, enum.Enum):
    scheduled = "scheduled"
    completed = "completed"
    cancelled = "cancelled"
    no_show = "no_show"


class InterviewMode(str, enum.Enum):
    video = "video"
    onsite = "onsite"
    phone = "phone"


class OfferStatus(str, enum.Enum):
    draft = "draft"
    sent = "sent"
    accepted = "accepted"
    declined = "declined"
    withdrawn = "withdrawn"
    expired = "expired"


class OnboardingStatus(str, enum.Enum):
    in_progress = "in_progress"
    completed = "completed"


class TaskType(str, enum.Enum):
    document = "document"  # new hire uploads a file
    form = "form"  # new hire fills a form (stored as JSON)
    acknowledge = "acknowledge"  # new hire reads & acknowledges a policy
    hr = "hr"  # internal task done by HR/IT


class TaskStatus(str, enum.Enum):
    pending = "pending"
    submitted = "submitted"
    approved = "approved"
    rejected = "rejected"


def _enum(e: type[enum.Enum], name: str) -> Enum:
    return Enum(e, name=name, values_callable=lambda x: [m.value for m in x])


# ---------------------------------------------------------------- tables
class TimestampMixin:
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())


class User(TimestampMixin, Base):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(primary_key=True)
    full_name: Mapped[str] = mapped_column(String(120))
    email: Mapped[str] = mapped_column(String(190), unique=True, index=True)
    password_hash: Mapped[str] = mapped_column(String(255))
    role: Mapped[Role] = mapped_column(_enum(Role, "user_role"), default=Role.recruiter)
    designation: Mapped[str | None] = mapped_column(String(120))
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)

    @property
    def initials(self) -> str:
        parts = self.full_name.split()
        return "".join(p[0] for p in parts[:2]).upper()


class Department(Base):
    __tablename__ = "departments"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(100), unique=True)


class Job(TimestampMixin, Base):
    __tablename__ = "jobs"

    id: Mapped[int] = mapped_column(primary_key=True)
    title: Mapped[str] = mapped_column(String(150))
    department_id: Mapped[int | None] = mapped_column(ForeignKey("departments.id"))
    location: Mapped[str] = mapped_column(String(120))
    employment_type: Mapped[str] = mapped_column(String(40), default="Full-time")
    experience: Mapped[str | None] = mapped_column(String(60))
    salary_min: Mapped[float | None] = mapped_column(Numeric(12, 2))
    salary_max: Mapped[float | None] = mapped_column(Numeric(12, 2))
    openings: Mapped[int] = mapped_column(Integer, default=1)
    description: Mapped[str] = mapped_column(Text)
    requirements: Mapped[str | None] = mapped_column(Text)
    status: Mapped[JobStatus] = mapped_column(_enum(JobStatus, "job_status"), default=JobStatus.draft)
    hiring_manager_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    created_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, server_default=func.now(), onupdate=func.now()
    )

    department: Mapped[Department | None] = relationship()
    hiring_manager: Mapped[User | None] = relationship(foreign_keys=[hiring_manager_id])
    applications: Mapped[list[Application]] = relationship(
        back_populates="job", cascade="all, delete-orphan"
    )


class Candidate(TimestampMixin, Base):
    __tablename__ = "candidates"

    id: Mapped[int] = mapped_column(primary_key=True)
    full_name: Mapped[str] = mapped_column(String(120))
    email: Mapped[str] = mapped_column(String(190), unique=True, index=True)
    phone: Mapped[str | None] = mapped_column(String(30))
    location: Mapped[str | None] = mapped_column(String(120))
    linkedin_url: Mapped[str | None] = mapped_column(String(255))
    current_company: Mapped[str | None] = mapped_column(String(120))
    years_experience: Mapped[float | None] = mapped_column(Numeric(4, 1))

    applications: Mapped[list[Application]] = relationship(back_populates="candidate")


class Application(TimestampMixin, Base):
    __tablename__ = "applications"
    __table_args__ = (UniqueConstraint("job_id", "candidate_id", name="uq_job_candidate"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    job_id: Mapped[int] = mapped_column(ForeignKey("jobs.id", ondelete="CASCADE"))
    candidate_id: Mapped[int] = mapped_column(ForeignKey("candidates.id", ondelete="CASCADE"))
    stage: Mapped[Stage] = mapped_column(_enum(Stage, "app_stage"), default=Stage.applied, index=True)
    resume_path: Mapped[str | None] = mapped_column(String(255))
    resume_name: Mapped[str | None] = mapped_column(String(255))
    cover_letter: Mapped[str | None] = mapped_column(Text)
    source: Mapped[str] = mapped_column(String(60), default="Careers page")
    rating: Mapped[int | None] = mapped_column(Integer)  # 1–5 recruiter rating
    expected_ctc: Mapped[str | None] = mapped_column(String(60))
    notice_period: Mapped[str | None] = mapped_column(String(60))
    token: Mapped[str] = mapped_column(String(64), unique=True, default=new_token)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, server_default=func.now(), onupdate=func.now()
    )

    job: Mapped[Job] = relationship(back_populates="applications")
    candidate: Mapped[Candidate] = relationship(back_populates="applications")
    history: Mapped[list[StageHistory]] = relationship(
        cascade="all, delete-orphan", order_by="StageHistory.created_at.desc()"
    )
    notes: Mapped[list[Note]] = relationship(
        cascade="all, delete-orphan", order_by="Note.created_at.desc()"
    )
    interviews: Mapped[list[Interview]] = relationship(
        back_populates="application", cascade="all, delete-orphan", order_by="Interview.start_at"
    )
    offers: Mapped[list[Offer]] = relationship(
        back_populates="application", cascade="all, delete-orphan", order_by="Offer.created_at.desc()"
    )
    onboarding: Mapped[Onboarding | None] = relationship(
        back_populates="application", cascade="all, delete-orphan", uselist=False
    )

    @property
    def latest_offer(self) -> Offer | None:
        return self.offers[0] if self.offers else None


class StageHistory(Base):
    __tablename__ = "application_stage_history"

    id: Mapped[int] = mapped_column(primary_key=True)
    application_id: Mapped[int] = mapped_column(ForeignKey("applications.id", ondelete="CASCADE"))
    from_stage: Mapped[str | None] = mapped_column(String(20))
    to_stage: Mapped[str] = mapped_column(String(20))
    note: Mapped[str | None] = mapped_column(String(255))
    changed_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now(), index=True)

    changed_by: Mapped[User | None] = relationship()
    application: Mapped[Application] = relationship(viewonly=True)


class Note(Base):
    __tablename__ = "application_notes"

    id: Mapped[int] = mapped_column(primary_key=True)
    application_id: Mapped[int] = mapped_column(ForeignKey("applications.id", ondelete="CASCADE"))
    author_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    body: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())

    author: Mapped[User | None] = relationship()


class AvailabilitySlot(Base):
    __tablename__ = "interviewer_availability"

    id: Mapped[int] = mapped_column(primary_key=True)
    interviewer_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    start_at: Mapped[datetime] = mapped_column(DateTime, index=True)
    end_at: Mapped[datetime] = mapped_column(DateTime)
    is_booked: Mapped[bool] = mapped_column(Boolean, default=False)

    interviewer: Mapped[User] = relationship()


class Interview(TimestampMixin, Base):
    __tablename__ = "interviews"

    id: Mapped[int] = mapped_column(primary_key=True)
    application_id: Mapped[int] = mapped_column(ForeignKey("applications.id", ondelete="CASCADE"))
    interviewer_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    slot_id: Mapped[int | None] = mapped_column(ForeignKey("interviewer_availability.id", ondelete="SET NULL"))
    round_name: Mapped[str] = mapped_column(String(80), default="Technical Round")
    start_at: Mapped[datetime] = mapped_column(DateTime, index=True)
    end_at: Mapped[datetime] = mapped_column(DateTime)
    mode: Mapped[InterviewMode] = mapped_column(_enum(InterviewMode, "interview_mode"), default=InterviewMode.video)
    location: Mapped[str | None] = mapped_column(String(255))  # meeting link or address
    status: Mapped[InterviewStatus] = mapped_column(
        _enum(InterviewStatus, "interview_status"), default=InterviewStatus.scheduled
    )
    feedback_rating: Mapped[int | None] = mapped_column(Integer)
    feedback_text: Mapped[str | None] = mapped_column(Text)
    recommendation: Mapped[str | None] = mapped_column(String(20))  # strong_yes/yes/no/strong_no
    reminder_sent: Mapped[bool] = mapped_column(Boolean, default=False)
    scheduled_by: Mapped[str] = mapped_column(String(20), default="recruiter")  # recruiter/auto/candidate

    application: Mapped[Application] = relationship(back_populates="interviews")
    interviewer: Mapped[User] = relationship()


class SchedulingRequest(TimestampMixin, Base):
    """A self-scheduling link sent to a candidate."""

    __tablename__ = "scheduling_requests"

    id: Mapped[int] = mapped_column(primary_key=True)
    application_id: Mapped[int] = mapped_column(ForeignKey("applications.id", ondelete="CASCADE"))
    round_name: Mapped[str] = mapped_column(String(80), default="Technical Round")
    duration_minutes: Mapped[int] = mapped_column(Integer, default=60)
    mode: Mapped[InterviewMode] = mapped_column(_enum(InterviewMode, "interview_mode"), default=InterviewMode.video)
    interviewer_ids: Mapped[list] = mapped_column(JSON)  # pool of eligible interviewers
    token: Mapped[str] = mapped_column(String(64), unique=True, default=new_token)
    is_used: Mapped[bool] = mapped_column(Boolean, default=False)

    application: Mapped[Application] = relationship()


class Offer(TimestampMixin, Base):
    __tablename__ = "offers"

    id: Mapped[int] = mapped_column(primary_key=True)
    application_id: Mapped[int] = mapped_column(ForeignKey("applications.id", ondelete="CASCADE"))
    position_title: Mapped[str] = mapped_column(String(150))
    annual_ctc: Mapped[float] = mapped_column(Numeric(12, 2))
    currency: Mapped[str] = mapped_column(String(5), default="INR")
    joining_bonus: Mapped[float | None] = mapped_column(Numeric(12, 2))
    joining_date: Mapped[date] = mapped_column(Date)
    expiry_date: Mapped[date] = mapped_column(Date)
    work_location: Mapped[str] = mapped_column(String(120))
    reporting_manager: Mapped[str | None] = mapped_column(String(120))
    probation_months: Mapped[int] = mapped_column(Integer, default=6)
    additional_terms: Mapped[str | None] = mapped_column(Text)
    status: Mapped[OfferStatus] = mapped_column(_enum(OfferStatus, "offer_status"), default=OfferStatus.draft)
    token: Mapped[str] = mapped_column(String(64), unique=True, default=new_token)
    pdf_path: Mapped[str | None] = mapped_column(String(255))
    sent_at: Mapped[datetime | None] = mapped_column(DateTime)
    viewed_at: Mapped[datetime | None] = mapped_column(DateTime)
    responded_at: Mapped[datetime | None] = mapped_column(DateTime)
    signature_name: Mapped[str | None] = mapped_column(String(120))
    signature_ip: Mapped[str | None] = mapped_column(String(64))
    decline_reason: Mapped[str | None] = mapped_column(Text)
    created_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))

    application: Mapped[Application] = relationship(back_populates="offers")
    created_by: Mapped[User | None] = relationship()


class Onboarding(TimestampMixin, Base):
    __tablename__ = "onboardings"

    id: Mapped[int] = mapped_column(primary_key=True)
    application_id: Mapped[int] = mapped_column(ForeignKey("applications.id", ondelete="CASCADE"), unique=True)
    start_date: Mapped[date] = mapped_column(Date)
    status: Mapped[OnboardingStatus] = mapped_column(
        _enum(OnboardingStatus, "onboarding_status"), default=OnboardingStatus.in_progress
    )
    employee_id: Mapped[str | None] = mapped_column(String(30))
    token: Mapped[str] = mapped_column(String(64), unique=True, default=new_token)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime)

    application: Mapped[Application] = relationship(back_populates="onboarding")
    tasks: Mapped[list[OnboardingTask]] = relationship(
        back_populates="onboarding", cascade="all, delete-orphan", order_by="OnboardingTask.sort_order"
    )

    @property
    def progress(self) -> int:
        if not self.tasks:
            return 0
        done = sum(1 for t in self.tasks if t.status == TaskStatus.approved)
        return round(done * 100 / len(self.tasks))


class OnboardingTask(Base):
    __tablename__ = "onboarding_tasks"

    id: Mapped[int] = mapped_column(primary_key=True)
    onboarding_id: Mapped[int] = mapped_column(ForeignKey("onboardings.id", ondelete="CASCADE"))
    title: Mapped[str] = mapped_column(String(150))
    description: Mapped[str | None] = mapped_column(String(500))
    category: Mapped[str] = mapped_column(String(60))
    task_type: Mapped[TaskType] = mapped_column(_enum(TaskType, "task_type"))
    form_key: Mapped[str | None] = mapped_column(String(40))  # which form schema to render
    status: Mapped[TaskStatus] = mapped_column(_enum(TaskStatus, "task_status"), default=TaskStatus.pending)
    document_path: Mapped[str | None] = mapped_column(String(255))
    document_name: Mapped[str | None] = mapped_column(String(255))
    form_data: Mapped[dict | None] = mapped_column(JSON)
    reviewer_comment: Mapped[str | None] = mapped_column(String(500))
    due_date: Mapped[date | None] = mapped_column(Date)
    sort_order: Mapped[int] = mapped_column(Integer, default=0)
    submitted_at: Mapped[datetime | None] = mapped_column(DateTime)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime)

    onboarding: Mapped[Onboarding] = relationship(back_populates="tasks")


class EmailLog(Base):
    __tablename__ = "email_log"

    id: Mapped[int] = mapped_column(primary_key=True)
    to_email: Mapped[str] = mapped_column(String(190), index=True)
    subject: Mapped[str] = mapped_column(String(255))
    body_html: Mapped[str] = mapped_column(Text)
    category: Mapped[str] = mapped_column(String(40), default="general")
    status: Mapped[str] = mapped_column(String(20), default="logged")  # sent / logged / failed
    error: Mapped[str | None] = mapped_column(String(500))
    attachment_name: Mapped[str | None] = mapped_column(String(255))
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now(), index=True)
