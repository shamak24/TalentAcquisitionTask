"""Jinja2 setup, template filters and flash messages."""
from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal

from fastapi import Request
from fastapi.responses import RedirectResponse
from fastapi.templating import Jinja2Templates

from app.config import BASE_DIR, settings

templates = Jinja2Templates(directory=str(BASE_DIR / "app" / "templates"))

STAGE_META = {
    "applied": ("Applied", "slate"),
    "screening": ("Screening", "blue"),
    "interview": ("Interview", "violet"),
    "offer": ("Offer", "amber"),
    "hired": ("Hired", "green"),
    "rejected": ("Rejected", "red"),
    "withdrawn": ("Withdrawn", "gray"),
}

STATUS_COLORS = {
    # jobs
    "draft": "gray", "open": "green", "closed": "slate",
    # interviews
    "scheduled": "blue", "completed": "green", "cancelled": "red", "no_show": "red",
    # offers
    "sent": "blue", "accepted": "green", "declined": "red", "expired": "gray",
    # onboarding / tasks
    "in_progress": "amber", "pending": "gray", "submitted": "blue", "approved": "green",
    "rejected": "red", "logged": "slate", "failed": "red",
}


def _val(v):
    return getattr(v, "value", v)


def fmt_date(value, fmt: str = "%d %b %Y") -> str:
    if not value:
        return "—"
    return value.strftime(fmt)


def fmt_datetime(value, fmt: str = "%d %b %Y, %I:%M %p") -> str:
    if not value:
        return "—"
    return value.strftime(fmt)


def fmt_time(value) -> str:
    return value.strftime("%I:%M %p") if value else "—"


def fmt_money(value, currency: str = "INR") -> str:
    if value is None:
        return "—"
    amount = float(value) if isinstance(value, Decimal) else value
    symbol = {"INR": "₹", "USD": "$", "EUR": "€", "GBP": "£"}.get(currency, currency + " ")
    if currency == "INR":
        # Indian digit grouping: 12,34,567
        s = f"{int(round(amount)):d}"
        if len(s) > 3:
            head, tail = s[:-3], s[-3:]
            groups = []
            while len(head) > 2:
                groups.insert(0, head[-2:])
                head = head[:-2]
            if head:
                groups.insert(0, head)
            s = ",".join(groups) + "," + tail
        return f"{symbol}{s}"
    return f"{symbol}{amount:,.0f}"


def time_ago(value) -> str:
    if not value:
        return ""
    delta = datetime.now() - value
    seconds = int(delta.total_seconds())
    if seconds < 60:
        return "just now"
    if seconds < 3600:
        return f"{seconds // 60}m ago"
    if seconds < 86400:
        return f"{seconds // 3600}h ago"
    if seconds < 86400 * 30:
        return f"{seconds // 86400}d ago"
    return fmt_date(value)


def stage_label(stage) -> str:
    return STAGE_META.get(_val(stage), (str(_val(stage)).title(), "gray"))[0]


def stage_badge(stage) -> str:
    label, color = STAGE_META.get(_val(stage), (str(_val(stage)).title(), "gray"))
    return f'<span class="badge badge-{color}">{label}</span>'


def status_badge(status) -> str:
    v = _val(status)
    color = STATUS_COLORS.get(v, "gray")
    return f'<span class="badge badge-{color}">{str(v).replace("_", " ").title()}</span>'


def initials(name: str | None) -> str:
    parts = (name or "?").split()
    return "".join(p[0] for p in parts[:2]).upper()


templates.env.filters.update(
    initials=initials,
    date=fmt_date,
    datetime=fmt_datetime,
    time=fmt_time,
    money=fmt_money,
    ago=time_ago,
    stage_label=stage_label,
    val=_val,
)
templates.env.globals.update(
    settings=settings,
    stage_badge=stage_badge,
    status_badge=status_badge,
    today=date.today,
    now=datetime.now,
)


# ---------------------------------------------------------------- helpers
def flash(request: Request, message: str, category: str = "success",
          link: tuple[str, str] | None = None) -> None:
    """Queue a one-time message. ``link`` is an optional (label, url) next-step shortcut."""
    item = {"msg": message, "cat": category}
    if link:
        item["link_label"], item["link_url"] = link
    request.session.setdefault("_flashes", []).append(item)


def pop_flashes(request: Request) -> list[dict]:
    return request.session.pop("_flashes", [])


templates.env.globals["pop_flashes"] = pop_flashes


def render(request: Request, name: str, context: dict | None = None, status_code: int = 200):
    ctx = {"user": getattr(request.state, "user", None)}
    if context:
        ctx.update(context)
    return templates.TemplateResponse(request, name, ctx, status_code=status_code)


def redirect(url: str) -> RedirectResponse:
    return RedirectResponse(url, status_code=303)
