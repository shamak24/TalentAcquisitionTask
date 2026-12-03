"""TalentFlow — Talent Acquisition & Onboarding platform (FastAPI + MySQL)."""
from __future__ import annotations

import asyncio
import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.responses import RedirectResponse
from fastapi.staticfiles import StaticFiles
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.middleware.sessions import SessionMiddleware

from app.config import BASE_DIR, check_production_settings, settings
from app.database import SessionLocal, init_db
from app.routers import (
    api,
    applications,
    auth,
    dashboard,
    interviews,
    jobs,
    offers,
    onboarding,
    outbox,
    public,
    users,
)
from app.security import Forbidden, NotAuthenticated
from app.services.offers import expire_offers
from app.services.scheduling import send_due_reminders
from app.templating import render

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("talentflow")

if settings.is_production:
    _problems = check_production_settings(settings)
    if _problems:
        raise RuntimeError("Refusing to start in production mode:\n  - " + "\n  - ".join(_problems))


def run_automations() -> dict:
    """Periodic jobs: interview reminders and offer expiry."""
    db = SessionLocal()
    try:
        result = {"reminders": send_due_reminders(db), "expired_offers": expire_offers(db)}
        db.commit()
        return result
    except Exception:
        db.rollback()
        log.exception("Automation run failed")
        return {}
    finally:
        db.close()


async def _scheduler_loop() -> None:
    while True:
        result = await asyncio.to_thread(run_automations)
        if any(result.values()):
            log.info("Automations: %s", result)
        await asyncio.sleep(settings.SCHEDULER_INTERVAL_SECONDS)


@asynccontextmanager
async def lifespan(_: FastAPI):
    init_db()
    task = asyncio.create_task(_scheduler_loop()) if settings.ENABLE_SCHEDULER else None
    yield
    if task:
        task.cancel()


app = FastAPI(
    title=f"{settings.APP_NAME} API",
    description="Talent Acquisition & Onboarding: ATS, interview scheduling, digital offers, paperless onboarding.",
    version="1.0.0",
    lifespan=lifespan,
    # Interactive API docs are handy in development; hidden in production.
    docs_url=None if settings.is_production else "/docs",
    redoc_url=None if settings.is_production else "/redoc",
    openapi_url=None if settings.is_production else "/openapi.json",
)
app.add_middleware(
    SessionMiddleware, secret_key=settings.SECRET_KEY, session_cookie="talentflow_session",
    same_site="lax", max_age=60 * 60 * 12,
    https_only=settings.uses_https,  # session cookie only sent over HTTPS when the site is served on https
)
app.mount("/static", StaticFiles(directory=str(BASE_DIR / "app" / "static")), name="static")

for r in (auth, dashboard, jobs, applications, interviews, offers, onboarding, outbox, users, public, api):
    app.include_router(r.router)


@app.exception_handler(NotAuthenticated)
async def _not_authenticated(request: Request, _exc: NotAuthenticated):
    return RedirectResponse(f"/login?next={request.url.path}", status_code=303)


@app.exception_handler(Forbidden)
async def _forbidden(request: Request, _exc: Forbidden):
    return render(request, "error.html", {"code": 403, "title": "Access denied",
                                          "message": "Your role doesn't have permission to view this page."},
                  status_code=403)


@app.exception_handler(StarletteHTTPException)
async def _http_error(request: Request, exc: StarletteHTTPException):
    if request.url.path.startswith("/api/"):
        from fastapi.responses import JSONResponse
        return JSONResponse({"detail": exc.detail}, status_code=exc.status_code)
    titles = {404: "Page not found", 400: "Bad request", 410: "Link expired"}
    return render(request, "error.html", {"code": exc.status_code,
                                          "title": titles.get(exc.status_code, "Something went wrong"),
                                          "message": exc.detail if isinstance(exc.detail, str) else ""},
                  status_code=exc.status_code)


@app.get("/health", include_in_schema=False)
def health():
    return {"status": "ok"}
