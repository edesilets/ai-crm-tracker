from fastapi import Depends, FastAPI
from fastapi.responses import JSONResponse
from sqlalchemy import text
from sqlalchemy.orm import Session

from .db import get_db
from .routers import auth, billing, customers, pricing, properties, reports, work
from .security import current_user

app = FastAPI(
    title="Desilets Landworks CRM",
    description=(
        "Customers, properties, pricing, quotes, agreements, snow events, jobs, "
        "invoices, payments, photos and reports.\n\n"
        "Every endpoint except `/auth/login` and `/health` needs a token: log in "
        "with `POST /auth/login`, then click **Authorize** and paste the token."
    ),
)

# Login and health checks are open; everything else needs a logged-in user.
app.include_router(auth.public)
protected = [Depends(current_user)]
for module in (auth, customers, properties, pricing, work, billing, reports):
    app.include_router(module.router, dependencies=protected)


@app.get("/health", tags=["health"])
def health(db: Session = Depends(get_db)):
    try:
        db.execute(text("SELECT 1"))
    except Exception as exc:
        return JSONResponse({"status": "error", "postgres": str(exc)}, status_code=503)
    return {"status": "ok"}
