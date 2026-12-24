from fastapi import FastAPI
from fastapi.responses import JSONResponse
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from starlette.middleware.sessions import SessionMiddleware

from app.api import analytics, auth, brands, campaigns, connections, content, media, style, website
from app.config import get_settings
from app.db import engine

settings = get_settings()
is_prod = settings.env == "production"
app = FastAPI(
    title="Social Media Manager Agent",
    docs_url=None if is_prod else "/api/docs",
    openapi_url=None if is_prod else "/api/openapi.json",
)
# Starlette's session cookie is signed and HTTP-only.
app.add_middleware(
    SessionMiddleware,
    secret_key=settings.secret_key,
    session_cookie="smm_session",
    same_site="lax",
    https_only=is_prod,
    max_age=7 * 24 * 3600,
)
for module in (auth, brands, connections, campaigns, content, analytics, media, style, website):
    app.include_router(module.router)


@app.exception_handler(IntegrityError)
def database_refused(_, exc: IntegrityError):
    if "no valid human approval" not in str(exc.orig):
        raise exc
    return JSONResponse({"detail": "This exact version needs approval for the connected account"}, 409)


@app.get("/api/health")
def health():
    with engine.connect() as conn:
        conn.execute(text("select 1"))
    return {"ok": True}
