from datetime import UTC, date, datetime, timedelta

from .conftest import ok


def now_iso() -> str:
    return datetime.now(UTC).isoformat()


def test_snow_event_schedules_jobs_and_prices_by_snowfall(
    api, make_customer, make_property, plow_agreement, services
):
    c = make_customer()
    p1 = make_property(c["id"])
    p2 = make_property(c["id"], name="Shop")
    plow_agreement(p1["id"])
    plow_agreement(p2["id"])

    event = ok(
        api.post(
            "/snow-events",
            json={
                "name": "Dec nor'easter",
                "started_at": now_iso(),
                "snowfall_in": "8",
            },
        ),
        201,
    )
    jobs = ok(
        api.post(
            f"/snow-events/{event['id']}/jobs",
            json={"property_ids": [p1["id"], p2["id"]]},
        ),
        201,
    )
    assert len(jobs) == 2
    assert all(j["status"] == "scheduled" and j["agreement_id"] for j in jobs)
    assert len(ok(api.get("/jobs", params={"snow_event_id": event["id"]}))) == 2

    job = jobs[0]
    # No unit_price: priced from the agreement using the event's 8 in.
    job = ok(
        api.post(
            f"/jobs/{job['id']}/items",
            json={"service_id": services["snow_plowing"]},
        ),
        201,
    )
    (item,) = job["items"]
    assert item["unit_price"] == "65.00"
    assert "tier" in item["pricing_note"]
    assert job["total"] == "65.00"

    # The crew measured 13 in on site: repricing uses the measured depth.
    ok(api.post(f"/jobs/{job['id']}/start"))
    job = ok(api.post(f"/jobs/{job['id']}/complete", json={"measured_depth_in": "13"}))
    assert job["status"] == "completed"
    job = ok(api.post(f"/jobs/{job['id']}/reprice"))
    assert job["total"] == "90.00"

    site = ok(api.get(f"/jobs/{job['id']}/site"))
    assert site["customer_id"] == c["id"]
    assert site["latitude"] == 44.47


def test_job_without_agreement_needs_a_price(api, make_property, services):
    p = make_property()
    r = api.post(
        "/jobs",
        json={"property_id": p["id"], "items": [{"service_id": services["shoveling"]}]},
    )
    assert r.status_code == 422
    job = ok(
        api.post(
            "/jobs",
            json={
                "property_id": p["id"],
                "items": [
                    {
                        "service_id": services["dump_trailer"],
                        "quantity": "2",
                        "unit_price": "150",
                    }
                ],
            },
        ),
        201,
    )
    assert job["agreement_id"] is None
    assert job["total"] == "300.00"
    ok(api.post(f"/jobs/{job['id']}/cancel"))
    assert ok(api.get(f"/jobs/{job['id']}"))["status"] == "cancelled"
    assert api.post(f"/jobs/{job['id']}/start").status_code == 409


def completed_job(api, property_id, service_id, price="100") -> dict:
    job = ok(
        api.post(
            "/jobs",
            json={
                "property_id": property_id,
                "scheduled_at": now_iso(),
                "items": [{"service_id": service_id, "unit_price": price}],
            },
        ),
        201,
    )
    return ok(api.post(f"/jobs/{job['id']}/complete", json={}))


def test_invoice_payment_lifecycle(api, make_customer, make_property, services):
    c = make_customer(billing_terms="net_30")
    p = make_property(c["id"])
    job = completed_job(api, p["id"], services["land_clearing"], "400")

    inv = ok(
        api.post(
            "/invoices",
            json={
                "customer_id": c["id"],
                "property_id": p["id"],
                "job_ids": [job["id"]],
                "items": [{"description": "Disposal fee", "unit_price": "50"}],
            },
        ),
        201,
    )
    assert inv["invoice_number"] == "INV-1001"
    assert inv["status"] == "draft"
    assert inv["total"] == "450.00"
    # Draft invoices don't count as owed.
    assert ok(api.get(f"/customers/{c['id']}"))["has_open_work"] is False

    # A job's items can only be billed once.
    r = api.post("/invoices", json={"customer_id": c["id"], "job_ids": [job["id"]]})
    assert r.status_code in (409, 422)
    # Can't pay a draft.
    r = api.post(
        f"/invoices/{inv['id']}/payments", json={"amount": "10", "method": "cash"}
    )
    assert r.status_code == 409

    inv = ok(api.post(f"/invoices/{inv['id']}/issue", json={}))
    assert inv["status"] == "issued"
    assert inv["issued_on"] == str(date.today())
    assert inv["due_on"] == str(date.today() + timedelta(days=30))
    cust = ok(api.get(f"/customers/{c['id']}"))
    assert cust["unpaid_balance"] == "450.00"
    assert cust["has_open_work"] is True

    # Billed job items are locked.
    item_id = job["items"][0]["id"]
    assert api.delete(f"/job-items/{item_id}").status_code == 409

    pay = ok(
        api.post(
            f"/invoices/{inv['id']}/payments",
            json={"amount": "200", "method": "check", "reference": "1042"},
        ),
        201,
    )
    assert pay["customer_id"] == c["id"]
    inv = ok(api.get(f"/invoices/{inv['id']}"))
    assert inv["status"] == "partially_paid"
    assert inv["balance_due"] == "250.00"

    r = api.post(
        f"/invoices/{inv['id']}/payments", json={"amount": "300", "method": "zelle"}
    )
    assert r.status_code == 422  # more than the balance
    assert api.post(f"/invoices/{inv['id']}/void").status_code == 409  # has payments

    ok(
        api.post(
            f"/invoices/{inv['id']}/payments", json={"amount": "250", "method": "venmo"}
        ),
        201,
    )
    inv = ok(api.get(f"/invoices/{inv['id']}"))
    assert inv["status"] == "paid"
    assert inv["balance_due"] == "0.00"
    cust = ok(api.get(f"/customers/{c['id']}"))
    assert cust["unpaid_balance"] == "0.00"
    assert cust["has_open_work"] is False

    payments = ok(api.get("/payments", params={"customer_id": c["id"]}))
    assert sorted(x["amount"] for x in payments) == ["200.00", "250.00"]
    paid = ok(api.get("/invoices", params={"status": "paid"}))
    assert [x["id"] for x in paid] == [inv["id"]]


def test_overdue_and_void(api, make_customer, make_property, services):
    c = make_customer()
    p = make_property(c["id"])
    job = completed_job(api, p["id"], services["salting"], "40")
    inv = ok(
        api.post("/invoices", json={"customer_id": c["id"], "job_ids": [job["id"]]}),
        201,
    )
    past = date.today() - timedelta(days=40)
    inv = ok(
        api.post(
            f"/invoices/{inv['id']}/issue",
            json={"issued_on": str(past), "due_on": str(past + timedelta(days=15))},
        )
    )
    assert inv["status"] == "overdue"
    overdue = ok(api.get("/invoices", params={"status": "overdue"}))
    assert [x["id"] for x in overdue] == [inv["id"]]

    inv = ok(api.post(f"/invoices/{inv['id']}/void"))
    assert inv["status"] == "void"
    assert ok(api.get(f"/customers/{c['id']}"))["unpaid_balance"] == "0.00"
    # Voiding frees the job's items to be billed again.
    again = ok(
        api.post("/invoices", json={"customer_id": c["id"], "job_ids": [job["id"]]}),
        201,
    )
    assert again["total"] == "40.00"


def test_callback_keeps_customer_open(api, make_customer, make_property, services):
    c = make_customer()
    p = make_property(c["id"])
    job = completed_job(api, p["id"], services["snow_plowing"], "60")
    cb = ok(
        api.post(
            f"/jobs/{job['id']}/callbacks",
            json={"reason": "Plow left a windrow at the mailbox"},
        ),
        201,
    )
    assert ok(api.get(f"/customers/{c['id']}"))["has_open_work"] is True
    assert (
        ok(api.get("/customers", params={"has_open_work": "true"}))[0]["id"] == c["id"]
    )
    outstanding = ok(api.get("/callbacks", params={"outstanding": "true"}))
    assert [x["id"] for x in outstanding] == [cb["id"]]

    ok(api.post(f"/callbacks/{cb['id']}/complete", json={}))
    assert ok(api.get(f"/customers/{c['id']}"))["has_open_work"] is False
    assert ok(api.get("/callbacks", params={"outstanding": "true"})) == []
