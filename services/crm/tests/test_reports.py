from .conftest import ok
from .test_work_billing import completed_job


def billed(api, customer_id, property_id, service_id, price, pay=None):
    job = completed_job(api, property_id, service_id, price)
    inv = ok(
        api.post(
            "/invoices", json={"customer_id": customer_id, "job_ids": [job["id"]]}
        ),
        201,
    )
    ok(api.post(f"/invoices/{inv['id']}/issue", json={}))
    if pay:
        ok(
            api.post(
                f"/invoices/{inv['id']}/payments",
                json={"amount": pay, "method": "cash"},
            ),
            201,
        )
    return inv


def test_reports(api, make_customer, make_property, services):
    a = make_customer(first_name="Ann", status="active")
    b = make_customer(first_name="Ben")
    pa = make_property(a["id"])
    pb = make_property(b["id"])
    billed(api, a["id"], pa["id"], services["snow_plowing"], "100", pay="100")
    billed(api, a["id"], pa["id"], services["salting"], "50", pay="20")
    billed(api, b["id"], pb["id"], services["land_grading"], "300")

    q1 = ok(api.post("/quotes", json={"property_id": pa["id"], "title": "A"}), 201)
    q2 = ok(api.post("/quotes", json={"property_id": pb["id"], "title": "B"}), 201)
    ok(api.patch(f"/quotes/{q1['id']}", json={"status": "sent"}))
    ok(api.patch(f"/quotes/{q2['id']}", json={"status": "declined"}))

    dash = ok(api.get("/dashboard"))
    assert dash["customers_total"] == 2
    assert dash["customers_by_status"] == {"active": 1, "lead": 1}
    assert dash["customers_with_open_work"] == 2
    assert dash["jobs_completed"] == 3
    assert dash["payments_received"] == "120.00"
    assert dash["outstanding_balance"] == "330.00"
    assert dash["outstanding_quotes"] == 1

    rev = {r["id"]: r for r in ok(api.get("/reports/revenue"))}
    assert rev[a["id"]]["invoiced"] == "150.00"
    assert rev[a["id"]]["balance"] == "30.00"
    assert rev[b["id"]]["paid"] == "0.00"
    by_prop = ok(api.get("/reports/revenue", params={"group_by": "property"}))
    assert {r["id"]: r["invoiced"] for r in by_prop} == {
        pa["id"]: "150.00",
        pb["id"]: "300.00",
    }

    (season,) = ok(api.get("/reports/seasonal-revenue"))
    assert season["invoiced"] == "450.00"
    assert season["jobs_completed"] == 3

    unpaid = ok(api.get("/reports/unpaid-invoices"))
    assert sorted(u["balance"] for u in unpaid) == ["30.00", "300.00"]

    payments = ok(api.get("/reports/payments"))
    assert payments["total"] == "120.00"
    assert payments["by_method"] == {"cash": "120.00"}

    jobs = ok(api.get("/reports/jobs", params={"customer_id": a["id"]}))
    assert len(jobs) == 2

    ok(
        api.post(
            "/activities",
            json={"customer_id": b["id"], "activity_type": "call", "description": "Hi"},
        ),
        201,
    )
    assert ok(api.get("/reports/customer-activity"))

    acceptance = ok(api.get("/reports/quote-acceptance"))
    assert acceptance["total"] == 2
    assert acceptance["by_status"] == {"sent": 1, "declined": 1}
    assert acceptance["acceptance_rate"] == 0.0
