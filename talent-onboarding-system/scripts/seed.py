"""Populate the database with realistic demo data.

    python -m scripts.seed           # create tables (if missing) and seed when empty
    python -m scripts.seed --reset   # DROP all tables, recreate and seed
"""
from __future__ import annotations

import random
import sys
from datetime import date, datetime, time, timedelta
from io import BytesIO

from reportlab.lib.pagesizes import A4
from reportlab.pdfgen import canvas
from sqlalchemy import select

from app.config import settings
from app.database import Base, SessionLocal, engine, init_db
from app.models import (
    Application,
    AvailabilitySlot,
    Candidate,
    Department,
    Interview,
    InterviewMode,
    InterviewStatus,
    Job,
    JobStatus,
    Note,
    Offer,
    Role,
    Stage,
    StageHistory,
    TaskStatus,
    User,
)
from app.security import hash_password
from app.services.offers import accept_offer, send_offer
from app.services.onboarding import acknowledge, submit_form
from app.services.scheduling import book_slot, create_scheduling_request, generate_slots

random.seed(42)
PASSWORD = "Password@123"


def fake_resume(name: str, title: str) -> bytes:
    buf = BytesIO()
    c = canvas.Canvas(buf, pagesize=A4)
    c.setFont("Helvetica-Bold", 20)
    c.drawString(60, 780, name)
    c.setFont("Helvetica", 12)
    c.drawString(60, 760, f"Applying for: {title}")
    c.line(60, 750, 535, 750)
    y = 725
    for line in [
        "SUMMARY",
        "Results-driven professional with hands-on experience building production systems.",
        "",
        "EXPERIENCE",
        "Software Engineer — Example Corp (2021 – present)",
        " • Built REST APIs serving 2M requests/day using Python and MySQL",
        " • Reduced p95 latency by 38% through query optimisation and caching",
        "",
        "EDUCATION",
        "B.Tech in Computer Science — Example Institute of Technology",
        "",
        "SKILLS",
        "Python, FastAPI, SQL, Docker, Git, AWS, React",
    ]:
        c.setFont("Helvetica-Bold" if line.isupper() else "Helvetica", 11)
        c.drawString(60, y, line)
        y -= 18
    c.showPage()
    c.save()
    return buf.getvalue()


def save_resume(name: str, title: str) -> tuple[str, str]:
    folder = settings.UPLOAD_DIR / "resumes"
    folder.mkdir(parents=True, exist_ok=True)
    fname = f"seed_{name.lower().replace(' ', '_')}.pdf"
    (folder / fname).write_bytes(fake_resume(name, title))
    return f"resumes/{fname}", f"{name.replace(' ', '_')}_Resume.pdf"


def at(days_ago: float) -> datetime:
    return (datetime.now() - timedelta(days=days_ago)).replace(microsecond=0)


def seed() -> None:
    db = SessionLocal()
    if db.scalar(select(User).limit(1)):
        print("Database already has data — skipping (use --reset to start over).")
        return

    # ------------------------------------------------ departments & users
    depts = {n: Department(name=n) for n in
             ["Engineering", "Product", "Design", "Marketing", "Sales", "People & HR", "Finance"]}
    db.add_all(depts.values())

    def user(name, email, role, designation):
        u = User(full_name=name, email=email, role=role, designation=designation,
                 password_hash=hash_password(PASSWORD))
        db.add(u)
        return u

    admin = user("Aarav Mehta", "admin@acme.example", Role.admin, "Head of People")
    priya = user("Priya Sharma", "priya@acme.example", Role.recruiter, "Senior Talent Partner")
    rahul = user("Rahul Verma", "rahul@acme.example", Role.interviewer, "Engineering Manager")
    ananya = user("Ananya Iyer", "ananya@acme.example", Role.interviewer, "Staff Engineer")
    karan = user("Karan Desai", "karan@acme.example", Role.interviewer, "Product Director")
    db.flush()

    # ------------------------------------------------ jobs
    def job(title, dept, loc, exp, lo, hi, status, manager, desc, reqs, days_ago, etype="Full-time", openings=1):
        j = Job(title=title, department_id=depts[dept].id, location=loc, experience=exp,
                salary_min=lo, salary_max=hi, status=status, hiring_manager_id=manager.id,
                description=desc, requirements=reqs, created_by_id=priya.id,
                created_at=at(days_ago), employment_type=etype, openings=openings)
        db.add(j)
        return j

    backend = job(
        "Senior Backend Engineer (Python)", "Engineering", "Bengaluru · Hybrid", "4–7 years",
        2400000, 3600000, JobStatus.open, rahul,
        "We're looking for a Senior Backend Engineer to design and scale the APIs that power our "
        "platform. You'll own services end-to-end — from data modelling in MySQL to deployment — and "
        "mentor engineers across the team.\n\nYou'll work closely with product and design to ship "
        "features used by thousands of customers every day.",
        "4+ years building backend services in Python (FastAPI, Django or Flask)\n"
        "Strong SQL skills and experience with MySQL or PostgreSQL\nExperience with Docker and CI/CD\n"
        "Clear written communication\nBonus: experience with event-driven systems", 21, openings=2)
    frontend = job(
        "Frontend Engineer (React)", "Engineering", "Remote · India", "2–5 years", 1600000, 2600000,
        JobStatus.open, ananya,
        "Build delightful, accessible interfaces for our web app. You'll partner with designers to turn "
        "ideas into polished, performant React experiences.",
        "2+ years with React and TypeScript\nEye for detail and accessibility\nExperience with design systems", 14)
    pm = job(
        "Product Manager — Hiring Platform", "Product", "Bengaluru · Hybrid", "3–6 years", 2800000, 4000000,
        JobStatus.open, karan,
        "Own the roadmap for our hiring products. Talk to customers, prioritise ruthlessly and work with "
        "engineering to deliver outcomes.",
        "3+ years of product management\nData-informed decision making\nExcellent stakeholder management", 10)
    designer = job(
        "Product Designer", "Design", "Mumbai · On-site", "2–4 years", 1400000, 2200000, JobStatus.open, karan,
        "Design end-to-end flows across web and mobile, from research through high-fidelity prototypes.",
        "Strong portfolio\nFigma expertise\nExperience running usability tests", 7)
    intern = job(
        "Software Engineering Intern", "Engineering", "Bengaluru · On-site", "Students / freshers",
        40000 * 12, 50000 * 12, JobStatus.open, rahul,
        "A 6-month internship working on real product features with mentorship from senior engineers.",
        "Final-year students or recent graduates\nKnowledge of Python or JavaScript\nCuriosity and ownership", 3,
        etype="Internship", openings=3)
    job("Marketing Lead", "Marketing", "Bengaluru", "6+ years", 3000000, 4200000, JobStatus.draft, admin,
        "Lead our brand and demand-generation efforts.", "6+ years in B2B marketing", 1)
    job("Finance Analyst", "Finance", "Pune", "1–3 years", 900000, 1300000, JobStatus.closed, admin,
        "Support monthly close, FP&A and reporting.", "CA Inter / MBA Finance\nAdvanced Excel", 60)
    db.flush()

    # ------------------------------------------------ availability (next 2 weeks)
    start = date.today() + timedelta(days=1)
    for person, (s, e) in [(rahul, (10, 17)), (ananya, (11, 18)), (karan, (14, 18)), (priya, (10, 13))]:
        generate_slots(db, person, start, start + timedelta(days=13), time(s), time(e), 60)
    db.flush()

    # ------------------------------------------------ candidates & applications
    people = [
        # name, company, yrs, job, stage, days_ago, rating
        ("Sneha Kapoor", "Flipkart", 5, backend, Stage.offer, 18, 5),
        ("Arjun Nair", "Swiggy", 6, backend, Stage.hired, 20, 5),
        ("Meera Joshi", "Razorpay", 4.5, backend, Stage.interview, 12, 4),
        ("Vikram Singh", "Infosys", 7, backend, Stage.interview, 9, 4),
        ("Rohan Gupta", "TCS", 3, backend, Stage.screening, 5, 3),
        ("Ishita Banerjee", "Freshworks", 4, backend, Stage.applied, 2, None),
        ("Aditya Rao", "Zoho", 5, backend, Stage.rejected, 15, 2),
        ("Kavya Reddy", "PhonePe", 3, frontend, Stage.interview, 8, 4),
        ("Nikhil Jain", "Paytm", 2.5, frontend, Stage.screening, 4, 3),
        ("Tanvi Kulkarni", "Myntra", 4, frontend, Stage.applied, 1, None),
        ("Siddharth Menon", "CRED", 5, pm, Stage.interview, 7, 4),
        ("Pooja Agarwal", "Ola", 4, pm, Stage.applied, 2, None),
        ("Farhan Qureshi", "Zomato", 6, pm, Stage.screening, 5, 4),
        ("Riya Malhotra", "Dunzo", 3, designer, Stage.applied, 1, None),
        ("Aman Choudhary", "Urban Company", 2, designer, Stage.screening, 3, 3),
        ("Divya Pillai", "IIT Madras", 0, intern, Stage.applied, 1, None),
        ("Harsh Vardhan", "BITS Pilani", 0, intern, Stage.applied, 2, None),
        ("Neha Saxena", "NIT Trichy", 0, intern, Stage.withdrawn, 3, None),
    ]
    flow = [Stage.applied, Stage.screening, Stage.interview, Stage.offer, Stage.hired]
    apps: dict[str, Application] = {}
    for i, (name, company, yrs, j, stage, days, rating) in enumerate(people):
        email = name.lower().replace(" ", ".") + "@example.com"
        cand = Candidate(full_name=name, email=email, phone=f"+91 98{random.randint(10000000, 99999999)}",
                         location=random.choice(["Bengaluru", "Mumbai", "Pune", "Hyderabad", "Chennai", "Delhi NCR"]),
                         current_company=company, years_experience=yrs,
                         linkedin_url=f"https://www.linkedin.com/in/{name.lower().replace(' ', '-')}",
                         created_at=at(days))
        db.add(cand)
        db.flush()
        rpath, rname = save_resume(name, j.title)
        app = Application(job_id=j.id, candidate_id=cand.id, resume_path=rpath, resume_name=rname,
                          stage=Stage.applied, rating=rating, created_at=at(days),
                          source=random.choice(["Careers page", "Careers page", "LinkedIn", "Referral"]),
                          expected_ctc=f"{random.randint(12, 40)} LPA" if yrs else "Stipend",
                          notice_period=random.choice(["Immediate", "30 days", "60 days", "90 days"]),
                          cover_letter=("I'm excited about this role because it combines my experience in "
                                        f"{company} with my interest in building great products.") if i % 3 == 0 else None)
        db.add(app)
        db.flush()
        # Build history up to the target stage
        db.add(StageHistory(application_id=app.id, from_stage=None, to_stage="applied",
                            note="Applied via careers page", created_at=at(days)))
        target_path = flow[: flow.index(stage) + 1] if stage in flow else [Stage.applied, Stage.screening]
        if stage in (Stage.offer, Stage.hired):
            target_path = flow[:3]  # offer/hired transitions are produced by the offer workflow below
        prev = Stage.applied
        step_day = days
        for st in target_path[1:]:
            step_day = max(step_day - random.uniform(1, 3), 0.2)
            db.add(StageHistory(application_id=app.id, from_stage=prev.value, to_stage=st.value,
                                changed_by_id=priya.id, created_at=at(step_day)))
            prev = st
        if stage not in flow:
            db.add(StageHistory(application_id=app.id, from_stage=prev.value, to_stage=stage.value,
                                changed_by_id=priya.id if stage == Stage.rejected else None,
                                note="Not a fit for the role" if stage == Stage.rejected else "Candidate withdrew",
                                created_at=at(max(step_day - 1, 0.1))))
        app.stage = stage if stage not in (Stage.offer, Stage.hired) else Stage.interview
        apps[name] = app
    db.flush()

    db.add(Note(application_id=apps["Meera Joshi"].id, author_id=priya.id,
                body="Strong on system design in the screening call. Keen on hybrid. Notice: 60 days."))
    db.add(Note(application_id=apps["Sneha Kapoor"].id, author_id=rahul.id,
                body="Excellent all-round. Team unanimously recommends hire."))

    # ------------------------------------------------ past interviews with feedback
    def past_interview(app, interviewer, days_ago, rnd, rating, rec, text):
        st = at(days_ago).replace(hour=11, minute=0, second=0)
        db.add(Interview(application_id=app.id, interviewer_id=interviewer.id, round_name=rnd, start_at=st,
                         end_at=st + timedelta(hours=1), mode=InterviewMode.video,
                         location=f"https://meet.jit.si/talentflow-demo-{app.id}",
                         status=InterviewStatus.completed, feedback_rating=rating, recommendation=rec,
                         feedback_text=text, reminder_sent=True, scheduled_by="auto", created_at=at(days_ago + 2)))

    past_interview(apps["Sneha Kapoor"], rahul, 10, "Technical Round", 5, "strong_yes",
                   "Deep understanding of Python internals and MySQL indexing. Designed a clean rate limiter.")
    past_interview(apps["Sneha Kapoor"], karan, 7, "Hiring Manager Round", 5, "strong_yes",
                   "Great ownership mindset and communication.")
    past_interview(apps["Arjun Nair"], ananya, 14, "Technical Round", 5, "strong_yes",
                   "Excellent problem solving; shipped similar systems at scale.")
    past_interview(apps["Meera Joshi"], ananya, 3, "Technical Round", 4, "yes",
                   "Solid fundamentals, good API design. Slightly light on observability.")
    past_interview(apps["Aditya Rao"], rahul, 11, "Technical Round", 2, "no",
                   "Struggled with SQL joins and concurrency questions.")
    # Interview that happened but has no feedback yet (shows up in "feedback due")
    st = at(1).replace(hour=15, minute=0, second=0)
    db.add(Interview(application_id=apps["Kavya Reddy"].id, interviewer_id=ananya.id, round_name="Technical Round",
                     start_at=st, end_at=st + timedelta(hours=1), mode=InterviewMode.video,
                     location="https://meet.jit.si/talentflow-demo-kavya", reminder_sent=True, scheduled_by="candidate"))
    db.flush()

    # ------------------------------------------------ upcoming interviews (uses the real booking engine)
    for name, pool, rnd in [("Meera Joshi", [rahul], "System Design"),
                            ("Vikram Singh", [rahul, ananya], "Technical Round"),
                            ("Siddharth Menon", [karan], "Product Case Study")]:
        slot = db.scalar(select(AvailabilitySlot).where(
            AvailabilitySlot.interviewer_id.in_([p.id for p in pool]), AvailabilitySlot.is_booked.is_(False))
            .order_by(AvailabilitySlot.start_at).offset(random.randint(0, 6)))
        book_slot(db, apps[name], slot, rnd, InterviewMode.video, scheduled_by="auto", actor=priya)
    create_scheduling_request(db, apps["Kavya Reddy"], [rahul.id, ananya.id], "Hiring Manager Round",
                              InterviewMode.video)
    db.flush()

    # ------------------------------------------------ offers
    sneha = apps["Sneha Kapoor"]
    o1 = Offer(application_id=sneha.id, position_title=backend.title, annual_ctc=3400000, currency="INR",
               joining_bonus=200000, joining_date=date.today() + timedelta(days=35),
               expiry_date=date.today() + timedelta(days=6), work_location="Bengaluru · Hybrid",
               reporting_manager=rahul.full_name, created_by_id=priya.id, created_at=at(2))
    db.add(o1)
    db.flush()
    db.refresh(o1)
    send_offer(db, o1, priya)

    arjun = apps["Arjun Nair"]
    o2 = Offer(application_id=arjun.id, position_title=backend.title, annual_ctc=3200000, currency="INR",
               joining_date=date.today() + timedelta(days=12), expiry_date=date.today() + timedelta(days=3),
               work_location="Bengaluru · Hybrid", reporting_manager=rahul.full_name,
               created_by_id=priya.id, created_at=at(6))
    db.add(o2)
    db.flush()
    db.refresh(o2)
    send_offer(db, o2, priya)
    accept_offer(db, o2, "Arjun Nair", "203.0.113.24")
    db.flush()

    # Arjun has completed part of the onboarding
    ob = arjun.onboarding
    db.refresh(ob)
    for t in ob.tasks:
        if t.form_key == "personal":
            submit_form(t, {"date_of_birth": "1994-06-12", "gender": "Male", "marital_status": "Single",
                            "blood_group": "O+", "current_address": "12, 4th Cross, Indiranagar, Bengaluru 560038",
                            "permanent_address": "Kochi, Kerala", "pan_number": "ABCPN1234K"})
            t.status = TaskStatus.approved
            t.completed_at = datetime.now()
        elif t.form_key == "emergency":
            submit_form(t, {"contact_name": "Lakshmi Nair", "relationship": "Mother", "contact_phone": "+91 9847012345"})
        elif t.form_key == "bank":
            submit_form(t, {"account_holder": "Arjun Nair", "bank_name": "HDFC Bank",
                            "account_number": "50100234567890", "ifsc": "HDFC0001234"})
        elif t.task_type.value == "acknowledge":
            acknowledge(t)
        elif t.title == "Create email & system accounts":
            t.status = TaskStatus.approved
            t.completed_at = datetime.now()

    db.commit()
    print("Seed complete.")
    print(f"  Staff login: admin@acme.example / priya@acme.example / rahul@acme.example  (password: {PASSWORD})")


if __name__ == "__main__":
    if settings.is_production and "--force" not in sys.argv:
        sys.exit("APP_ENV=production: refusing to load demo data (it creates accounts with a known password).\n"
                 "Create your admin with `python -m scripts.create_admin` instead, "
                 "or pass --force if you really want demo data.")
    if "--reset" in sys.argv:
        Base.metadata.drop_all(bind=engine)
        print("Dropped all tables.")
    init_db()
    seed()
