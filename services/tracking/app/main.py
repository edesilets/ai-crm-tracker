from fastapi import Depends, FastAPI
from fastapi.responses import JSONResponse
from sqlalchemy import text
from sqlalchemy.orm import Session

from . import cache
from .auth import current_user
from .db import get_db
from .routers import trips, vehicles

app = FastAPI(
    title="Vehicle Tracking",
    description=(
        "Vehicles, trips to CRM job sites, and live GPS positions.\n\n"
        "Log in with the CRM (`POST /auth/login` on the CRM service) and send "
        "that token here as `Authorization: Bearer <token>`."
    ),
)
# Every route except /health needs a CRM login.
for module in (vehicles, trips):
    app.include_router(module.router, dependencies=[Depends(current_user)])


@app.get("/health", tags=["health"])
def health(db: Session = Depends(get_db)):
    result, ok = {}, True
    try:
        db.execute(text("SELECT 1"))
        result["postgres"] = "ok"
    except Exception as exc:
        result["postgres"], ok = f"error: {exc}", False
    try:
        cache.client.ping()
        result["redis"] = "ok"
    except Exception as exc:
        result["redis"], ok = f"error: {exc}", False
    result["status"] = "ok" if ok else "error"
    return JSONResponse(result, status_code=200 if ok else 503)
