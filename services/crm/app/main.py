from fastapi import Depends, FastAPI
from fastapi.responses import JSONResponse
from sqlalchemy import text
from sqlalchemy.orm import Session

from .db import get_db
from .routers import customers, jobs, quotes

app = FastAPI(
    title="CRM",
    description="Customers, contact info, quotes, jobs, payments and callbacks.",
)
app.include_router(customers.router)
app.include_router(quotes.router)
app.include_router(jobs.router)


@app.get("/health", tags=["health"])
def health(db: Session = Depends(get_db)):
    try:
        db.execute(text("SELECT 1"))
    except Exception as exc:
        return JSONResponse({"status": "error", "postgres": str(exc)}, status_code=503)
    return {"status": "ok"}
