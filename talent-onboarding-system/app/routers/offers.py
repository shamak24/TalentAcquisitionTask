from __future__ import annotations

from datetime import date, timedelta

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import Response
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.config import settings
from app.database import get_db
from app.models import Application, Offer, OfferStatus, Stage, User
from app.security import current_user, require_recruiter
from app.services.offers import OfferError, render_offer_pdf, send_offer
from app.templating import flash, redirect, render

router = APIRouter(include_in_schema=False)

CURRENCIES = ["INR", "USD", "EUR", "GBP"]


@router.get("/offers")
def list_offers(request: Request, status: str = "", user: User = Depends(require_recruiter),
                db: Session = Depends(get_db)):
    q = select(Offer).order_by(Offer.created_at.desc())
    if status:
        q = q.where(Offer.status == OfferStatus(status))
    offers = db.scalars(q).all()
    counts = {k.value: v for k, v in db.execute(select(Offer.status, func.count()).group_by(Offer.status)).all()}
    return render(request, "staff/offers_list.html", {
        "offers": offers, "status": status, "counts": counts, "statuses": list(OfferStatus),
        "active": "offers",
    })


def _offer_form_ctx(app: Application, offer: Offer | None, form=None, error=None) -> dict:
    job = app.job
    defaults = {
        "position_title": job.title,
        "annual_ctc": int(job.salary_max or job.salary_min or 0) or "",
        "currency": "INR",
        "joining_date": (date.today() + timedelta(days=30)).isoformat(),
        "expiry_date": (date.today() + timedelta(days=7)).isoformat(),
        "work_location": job.location,
        "reporting_manager": job.hiring_manager.full_name if job.hiring_manager else "",
        "probation_months": 6,
        "joining_bonus": "",
        "additional_terms": "",
    }
    if offer:
        defaults.update({
            "position_title": offer.position_title, "annual_ctc": int(offer.annual_ctc),
            "currency": offer.currency, "joining_date": offer.joining_date.isoformat(),
            "expiry_date": offer.expiry_date.isoformat(), "work_location": offer.work_location,
            "reporting_manager": offer.reporting_manager or "", "probation_months": offer.probation_months,
            "joining_bonus": int(offer.joining_bonus) if offer.joining_bonus else "",
            "additional_terms": offer.additional_terms or "",
        })
    if form:
        defaults.update({k: form.get(k, "") for k in defaults})
    return {"app": app, "offer": offer, "f": defaults, "error": error, "currencies": CURRENCIES,
            "active": "offers"}


def _parse_offer_form(form) -> dict:
    def req(key, label):
        v = (form.get(key) or "").strip()
        if not v:
            raise OfferError(f"{label} is required.")
        return v

    try:
        ctc = float(req("annual_ctc", "Annual CTC").replace(",", ""))
        bonus_raw = (form.get("joining_bonus") or "").replace(",", "").strip()
        bonus = float(bonus_raw) if bonus_raw else None
        joining = date.fromisoformat(req("joining_date", "Joining date"))
        expiry = date.fromisoformat(req("expiry_date", "Offer expiry date"))
        probation = int(form.get("probation_months") or 6)
    except ValueError:
        raise OfferError("Please check the numbers and dates you entered.")
    if ctc <= 0:
        raise OfferError("Annual CTC must be greater than zero.")
    if expiry < date.today():
        raise OfferError("Offer expiry date cannot be in the past.")
    if joining < expiry:
        raise OfferError("Joining date should be after the offer expiry date.")
    return {
        "position_title": req("position_title", "Position title"),
        "annual_ctc": ctc, "joining_bonus": bonus, "currency": form.get("currency") or "INR",
        "joining_date": joining, "expiry_date": expiry,
        "work_location": req("work_location", "Work location"),
        "reporting_manager": (form.get("reporting_manager") or "").strip() or None,
        "probation_months": probation,
        "additional_terms": (form.get("additional_terms") or "").strip() or None,
    }


@router.get("/applications/{app_id}/offer/new")
def new_offer(app_id: int, request: Request, user: User = Depends(require_recruiter), db: Session = Depends(get_db)):
    app = db.get(Application, app_id)
    if not app:
        raise HTTPException(404, "Application not found")
    if app.stage in (Stage.hired, Stage.rejected, Stage.withdrawn):
        flash(request, f"Cannot create an offer for a {app.stage.value} application.", "error")
        return redirect(f"/applications/{app.id}")
    return render(request, "staff/offer_form.html", _offer_form_ctx(app, None))


@router.post("/applications/{app_id}/offer/new")
async def create_offer(app_id: int, request: Request, user: User = Depends(require_recruiter),
                       db: Session = Depends(get_db)):
    app = db.get(Application, app_id)
    if not app:
        raise HTTPException(404, "Application not found")
    form = await request.form()
    try:
        data = _parse_offer_form(form)
    except OfferError as exc:
        return render(request, "staff/offer_form.html", _offer_form_ctx(app, None, form, str(exc)), status_code=400)
    offer = Offer(application_id=app.id, created_by_id=user.id, **data)
    db.add(offer)
    db.commit()
    flash(request, "Offer draft saved. Check the letter preview below, then press “Send to candidate”.")
    return redirect(f"/offers/{offer.id}")


def _get_offer(db: Session, offer_id: int) -> Offer:
    offer = db.get(Offer, offer_id)
    if not offer:
        raise HTTPException(404, "Offer not found")
    return offer


@router.get("/offers/{offer_id}")
def offer_detail(offer_id: int, request: Request, user: User = Depends(require_recruiter),
                 db: Session = Depends(get_db)):
    offer = _get_offer(db, offer_id)
    return render(request, "staff/offer_detail.html", {
        "offer": offer, "app": offer.application, "cand": offer.application.candidate,
        "public_url": f"{settings.BASE_URL}/offer/{offer.token}", "active": "offers",
    })


@router.get("/offers/{offer_id}/edit")
def edit_offer(offer_id: int, request: Request, user: User = Depends(require_recruiter), db: Session = Depends(get_db)):
    offer = _get_offer(db, offer_id)
    if offer.status != OfferStatus.draft:
        flash(request, "Only draft offers can be edited.", "error")
        return redirect(f"/offers/{offer.id}")
    return render(request, "staff/offer_form.html", _offer_form_ctx(offer.application, offer))


@router.post("/offers/{offer_id}/edit")
async def update_offer(offer_id: int, request: Request, user: User = Depends(require_recruiter),
                       db: Session = Depends(get_db)):
    offer = _get_offer(db, offer_id)
    if offer.status != OfferStatus.draft:
        flash(request, "Only draft offers can be edited.", "error")
        return redirect(f"/offers/{offer.id}")
    form = await request.form()
    try:
        data = _parse_offer_form(form)
    except OfferError as exc:
        return render(request, "staff/offer_form.html",
                      _offer_form_ctx(offer.application, offer, form, str(exc)), status_code=400)
    for k, v in data.items():
        setattr(offer, k, v)
    db.commit()
    flash(request, "Offer updated.")
    return redirect(f"/offers/{offer.id}")


@router.post("/offers/{offer_id}/send")
def send(offer_id: int, request: Request, user: User = Depends(require_recruiter), db: Session = Depends(get_db)):
    offer = _get_offer(db, offer_id)
    try:
        send_offer(db, offer, user)
        db.commit()
        flash(request, f"Offer sent to {offer.application.candidate.email} with the PDF attached. "
              "You'll be emailed when they respond.",
              link=("Back to candidate", f"/applications/{offer.application_id}"))
    except OfferError as exc:
        db.rollback()
        flash(request, str(exc), "error")
    return redirect(f"/offers/{offer.id}")


@router.post("/offers/{offer_id}/withdraw")
def withdraw(offer_id: int, request: Request, user: User = Depends(require_recruiter), db: Session = Depends(get_db)):
    offer = _get_offer(db, offer_id)
    if offer.status in (OfferStatus.draft, OfferStatus.sent):
        offer.status = OfferStatus.withdrawn
        db.commit()
        flash(request, "Offer withdrawn.")
    else:
        flash(request, "This offer can no longer be withdrawn.", "error")
    return redirect(f"/offers/{offer.id}")


@router.get("/offers/{offer_id}/pdf")
def offer_pdf(offer_id: int, user: User = Depends(current_user), db: Session = Depends(get_db)):
    offer = _get_offer(db, offer_id)
    name = offer.application.candidate.full_name.replace(" ", "_")
    return Response(render_offer_pdf(offer), media_type="application/pdf",
                    headers={"Content-Disposition": f'inline; filename="Offer_{name}.pdf"'})
