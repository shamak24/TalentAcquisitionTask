"""Digital offer letters: PDF generation, sending, e-signature acceptance, expiry."""
from __future__ import annotations

from datetime import date, datetime
from io import BytesIO
from pathlib import Path

from reportlab.lib import colors
from reportlab.lib.enums import TA_RIGHT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import settings
from app.models import Offer, OfferStatus, Stage, User
from app.services.email import send_email
from app.services.onboarding import create_onboarding
from app.services.pipeline import move_stage
from app.templating import fmt_date, fmt_money

BRAND = colors.HexColor("#1f5e4b")
INK = colors.HexColor("#1d1c1a")
MUTED = colors.HexColor("#6e6a61")
LINE = colors.HexColor("#e2dfd6")


class OfferError(ValueError):
    pass


def _money(value, currency):
    # ReportLab's built-in fonts have no ₹ glyph, so spell the currency code instead.
    return fmt_money(value, currency).replace("₹", "INR ").replace("€", "EUR ").replace("£", "GBP ")


def render_offer_pdf(offer: Offer) -> bytes:
    app = offer.application
    cand = app.candidate
    buf = BytesIO()

    def _decorate(canvas, doc):
        canvas.saveState()
        w, h = A4
        canvas.setFillColor(BRAND)
        canvas.rect(20 * mm, h - 14 * mm, w - 40 * mm, 0.8 * mm, stroke=0, fill=1)
        canvas.setFont("Helvetica", 8)
        canvas.setFillColor(MUTED)
        canvas.drawString(20 * mm, 12 * mm, f"{settings.COMPANY_NAME} · {settings.COMPANY_ADDRESS}")
        canvas.drawRightString(w - 20 * mm, 12 * mm, f"Ref: OFR-{offer.id:05d} · Page {doc.page}")
        canvas.restoreState()

    doc = SimpleDocTemplate(
        buf, pagesize=A4, leftMargin=20 * mm, rightMargin=20 * mm,
        topMargin=22 * mm, bottomMargin=22 * mm,
        title=f"Offer Letter - {cand.full_name}", author=settings.COMPANY_NAME,
    )
    ss = getSampleStyleSheet()
    body = ParagraphStyle("body", parent=ss["Normal"], fontName="Times-Roman", fontSize=11.5,
                          leading=15.5, textColor=INK, spaceAfter=8)
    small = ParagraphStyle("small", parent=body, fontName="Helvetica", fontSize=8.5, textColor=MUTED, leading=12)
    h_company = ParagraphStyle("hc", parent=body, fontName="Helvetica-Bold", fontSize=14,
                               textColor=INK, spaceAfter=2)
    h_title = ParagraphStyle("ht", parent=body, fontName="Times-Bold", fontSize=14,
                             spaceBefore=10, spaceAfter=10)
    right = ParagraphStyle("r", parent=small, alignment=TA_RIGHT)

    story = [
        Table(
            [[Paragraph(settings.COMPANY_NAME, h_company),
              Paragraph(f"Date: {fmt_date(offer.sent_at or datetime.now())}<br/>"
                        f"Ref: OFR-{offer.id:05d}", right)]],
            colWidths=[106 * mm, 60 * mm],
            style=TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP"),
                              ("LEFTPADDING", (0, 0), (-1, -1), 0),
                              ("RIGHTPADDING", (0, 0), (-1, -1), 0)]),
        ),
        Paragraph(settings.COMPANY_ADDRESS, small),
        Spacer(1, 8 * mm),
        Paragraph(f"<b>{cand.full_name}</b><br/>{cand.email}"
                  + (f"<br/>{cand.phone}" if cand.phone else "")
                  + (f"<br/>{cand.location}" if cand.location else ""), body),
        Paragraph("Letter of Offer of Employment", h_title),
        Paragraph(f"Dear {cand.full_name.split()[0]},", body),
        Paragraph(
            f"We are delighted to invite you to join <b>{settings.COMPANY_NAME}</b> as "
            f"<b>{offer.position_title}</b>. We were impressed by your experience and believe you "
            f"will be a valuable addition to our team. The key terms of your employment are set out below.",
            body,
        ),
    ]

    rows = [
        ["Position", offer.position_title],
        ["Department", app.job.department.name if app.job.department else "—"],
        ["Work location", offer.work_location],
        ["Reporting to", offer.reporting_manager or "—"],
        ["Date of joining", fmt_date(offer.joining_date)],
        ["Annual CTC", _money(offer.annual_ctc, offer.currency)],
    ]
    if offer.joining_bonus:
        rows.append(["Joining bonus (one-time)", _money(offer.joining_bonus, offer.currency)])
    rows += [
        ["Probation period", f"{offer.probation_months} months"],
        ["Offer valid until", fmt_date(offer.expiry_date)],
    ]
    t = Table(rows, colWidths=[52 * mm, 114 * mm])
    t.setStyle(TableStyle([
        ("FONT", (0, 0), (0, -1), "Helvetica", 10),
        ("FONT", (1, 0), (1, -1), "Helvetica", 10),
        ("TEXTCOLOR", (0, 0), (0, -1), MUTED),
        ("TEXTCOLOR", (1, 0), (1, -1), INK),
        
        ("LINEBELOW", (0, 0), (-1, -1), 0.4, LINE),
        ("LINEABOVE", (0, 0), (-1, 0), 0.6, LINE),
        ("TOPPADDING", (0, 0), (-1, -1), 6), ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
        ("LEFTPADDING", (0, 0), (-1, -1), 0),
    ]))
    story += [Spacer(1, 2 * mm), t, Spacer(1, 6 * mm)]

    terms = [
        "Your compensation is subject to applicable statutory deductions. A detailed salary "
        "break-up will be shared with your appointment letter.",
        f"During the probation period of {offer.probation_months} months, either party may terminate "
        "employment with 15 days' written notice. Thereafter, the notice period is 60 days.",
        "This offer is contingent on satisfactory verification of your educational credentials, "
        "previous employment and identity documents, which you will submit through our paperless "
        "onboarding portal.",
        "You will be required to comply with the company's code of conduct, confidentiality and "
        "information-security policies.",
    ]
    if offer.additional_terms:
        terms += [line.strip() for line in offer.additional_terms.splitlines() if line.strip()]
    story.append(Paragraph("<b>Terms &amp; conditions</b>", body))
    for i, term in enumerate(terms, 1):
        story.append(Paragraph(f"{i}. {term}", body))

    story += [
        Spacer(1, 4 * mm),
        Paragraph(
            "Please confirm your acceptance by signing this offer electronically through the secure "
            f"link shared with you before <b>{fmt_date(offer.expiry_date)}</b>.",
            body,
        ),
        Paragraph("We look forward to welcoming you aboard!", body),
        Spacer(1, 8 * mm),
    ]

    sign_left = Paragraph(
        f"For <b>{settings.COMPANY_NAME}</b><br/><br/>"
        f"<font color='#1d1c1a' size='13'><font name='Times-Italic'>{offer.created_by.full_name if offer.created_by else 'HR Team'}</font></font><br/>"
        f"{offer.created_by.designation if offer.created_by and offer.created_by.designation else 'Human Resources'}",
        body,
    )
    if offer.status == OfferStatus.accepted:
        sign_right = Paragraph(
            "<b>Accepted by candidate</b><br/><br/>"
            f"<font color='#1d1c1a' size='13'><font name='Times-Italic'>{offer.signature_name}</font></font><br/>"
            f"<font size='8' color='#64748b'>E-signed on {offer.responded_at:%d %b %Y %H:%M} "
            f"from IP {offer.signature_ip}</font>",
            body,
        )
    else:
        sign_right = Paragraph("<b>Candidate acceptance</b><br/><br/>______________________<br/>"
                               "Signature &amp; date", body)
    story.append(Table([[sign_left, sign_right]], colWidths=[83 * mm, 83 * mm],
                       style=TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP"),
                                         ("LEFTPADDING", (0, 0), (-1, -1), 0)])))

    doc.build(story, onFirstPage=_decorate, onLaterPages=_decorate)
    return buf.getvalue()


def save_offer_pdf(offer: Offer) -> Path:
    folder = settings.UPLOAD_DIR / "offers"
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"offer_{offer.id}_{offer.token[:8]}.pdf"
    path.write_bytes(render_offer_pdf(offer))
    offer.pdf_path = str(path.relative_to(settings.UPLOAD_DIR))
    return path


def send_offer(db: Session, offer: Offer, actor: User | None) -> None:
    if offer.status not in (OfferStatus.draft,):
        raise OfferError("Only draft offers can be sent.")
    if offer.expiry_date < date.today():
        raise OfferError("The expiry date is in the past. Edit the offer first.")
    app = offer.application
    # Withdraw any other open offer for the same application.
    for other in app.offers:
        if other.id != offer.id and other.status == OfferStatus.sent:
            other.status = OfferStatus.withdrawn
    offer.status = OfferStatus.sent
    offer.sent_at = datetime.now()
    path = save_offer_pdf(offer)
    if app.stage != Stage.offer:
        move_stage(db, app, Stage.offer, actor, note="Offer letter sent", notify=False, force=True)
    send_email(
        db, app.candidate.email, f"Your offer from {settings.COMPANY_NAME} — {offer.position_title}",
        "offer_sent.html",
        {"offer": offer, "candidate": app.candidate, "url": f"{settings.BASE_URL}/offer/{offer.token}"},
        category="offer",
        attachment=(f"Offer_Letter_{app.candidate.full_name.replace(' ', '_')}.pdf",
                    path.read_bytes(), "application/pdf"),
    )


def accept_offer(db: Session, offer: Offer, signature_name: str, ip: str | None) -> None:
    if offer.status != OfferStatus.sent:
        raise OfferError("This offer can no longer be accepted.")
    if offer.expiry_date < date.today():
        offer.status = OfferStatus.expired
        raise OfferError("This offer has expired.")
    cand = offer.application.candidate
    if signature_name.strip().lower() != cand.full_name.strip().lower():
        raise OfferError("Please type your full name exactly as it appears on the offer to sign.")
    offer.status = OfferStatus.accepted
    offer.responded_at = datetime.now()
    offer.signature_name = signature_name.strip()
    offer.signature_ip = ip
    save_offer_pdf(offer)  # regenerate with signature block

    app = offer.application
    move_stage(db, app, Stage.hired, None, note="Offer accepted (e-signed)", notify=False, force=True)
    onboarding = create_onboarding(db, app, offer.joining_date)

    send_email(db, cand.email, f"Welcome to {settings.COMPANY_NAME}! Start your onboarding",
               "welcome_onboarding.html",
               {"candidate": cand, "offer": offer, "onboarding": onboarding,
                "url": f"{settings.BASE_URL}/onboard/{onboarding.token}"},
               category="onboarding")
    if offer.created_by:
        send_email(db, offer.created_by.email, f"Offer accepted: {cand.full_name}",
                   "offer_response_internal.html",
                   {"offer": offer, "candidate": cand, "accepted": True,
                    "app_url": f"{settings.BASE_URL}/applications/{app.id}"},
                   category="offer")


def decline_offer(db: Session, offer: Offer, reason: str | None) -> None:
    if offer.status != OfferStatus.sent:
        raise OfferError("This offer can no longer be declined.")
    offer.status = OfferStatus.declined
    offer.responded_at = datetime.now()
    offer.decline_reason = reason
    app = offer.application
    move_stage(db, app, Stage.withdrawn, None, note="Candidate declined the offer", notify=False, force=True)
    if offer.created_by:
        send_email(db, offer.created_by.email, f"Offer declined: {app.candidate.full_name}",
                   "offer_response_internal.html",
                   {"offer": offer, "candidate": app.candidate, "accepted": False,
                    "app_url": f"{settings.BASE_URL}/applications/{app.id}"},
                   category="offer")


def expire_offers(db: Session) -> int:
    stale = db.scalars(
        select(Offer).where(Offer.status == OfferStatus.sent, Offer.expiry_date < date.today())
    ).all()
    for offer in stale:
        offer.status = OfferStatus.expired
    return len(stale)
