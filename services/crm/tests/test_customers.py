import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from app.db import engine

from .conftest import ok


def test_create_customer_with_primary_contacts(api, make_customer):
    c = make_customer(
        company_name="Maple Plaza LLC",
        customer_type="commercial",
        phone="(802) 555-0142",
        email="office@mapleplaza.example",
        preferred_contact_method="text",
        lead_source="referral",
        billing_terms="net_30",
        follow_up_on="2026-12-10",
    )
    assert c["status"] == "lead"
    assert c["primary_phone"] == "(802) 555-0142"
    assert c["primary_email"] == "office@mapleplaza.example"
    assert c["display_name"]
    assert c["has_open_work"] is False
    assert c["unpaid_balance"] == "0.00"

    # One primary phone per customer: a new primary replaces the old one.
    cell = ok(
        api.post(
            f"/customers/{c['id']}/contacts",
            json={
                "kind": "phone",
                "value": "802-555-9999",
                "label": "cell",
                "is_primary": True,
            },
        ),
        201,
    )
    c = ok(api.get(f"/customers/{c['id']}"))
    assert c["primary_phone"] == "802-555-9999"
    assert len(c["contacts"]) == 3
    ok(api.delete(f"/contacts/{cell['id']}"), 204)
    assert ok(api.get(f"/customers/{c['id']}"))["primary_phone"] is None


def test_invalid_enum_is_rejected(api):
    r = api.post(
        "/customers", json={"first_name": "A", "last_name": "B", "status": "vip"}
    )
    assert r.status_code == 422


def test_search(api, make_customer, make_property):
    a = make_customer(first_name="Alice", last_name="Brown", phone="802-555-0101")
    b = make_customer(
        first_name="Bob",
        last_name="Green",
        company_name="Green Acres Farm",
        email="bob@greenacres.example",
        status="active",
    )
    make_property(a["id"], city="Essex", postal_code="05452")
    make_property(b["id"], street="9 Lake St", city="Colchester")

    def ids(**params):
        return [c["id"] for c in ok(api.get("/customers", params=params))]

    assert ids(q="alice") == [a["id"]]
    assert ids(q="green acres") == [b["id"]]
    assert ids(q="8025550101") == [a["id"]]  # phone digits, any formatting
    assert ids(q="555-0101") == [a["id"]]
    assert ids(q="greenacres.example") == [b["id"]]
    assert ids(q="Colchester") == [b["id"]]  # property address
    assert ids(q="05452") == [a["id"]]
    assert ids(status="active") == [b["id"]]

    props = ok(api.get("/properties", params={"q": "lake"}))
    assert [p["customer_id"] for p in props] == [b["id"]]
    assert len(ok(api.get("/properties", params={"postal_code": "0545"}))) == 1


def test_update_and_never_delete(api, make_customer):
    c = make_customer()
    updated = ok(api.patch(f"/customers/{c['id']}", json={"status": "inactive"}))
    assert updated["status"] == "inactive"
    assert api.patch(f"/customers/{c['id']}", json={"status": None}).status_code == 422

    # No delete endpoint, and the database refuses a delete too.
    assert api.delete(f"/customers/{c['id']}").status_code == 405
    with (
        pytest.raises(DBAPIError, match="cannot be deleted"),
        engine.begin() as conn,
    ):
        conn.execute(text("DELETE FROM customers WHERE id = :id"), {"id": c["id"]})
    ok(api.get(f"/customers/{c['id']}"))


def test_customer_with_none_one_or_many_properties(api, make_customer, make_property):
    none, one, many = make_customer(), make_customer(), make_customer()
    make_property(one["id"])
    make_property(many["id"])
    make_property(many["id"], name="Cabin")

    def count(c):
        return len(ok(api.get("/properties", params={"customer_id": c["id"]})))

    assert [count(none), count(one), count(many)] == [0, 1, 2]


def test_activities_and_follow_ups(api, make_customer, make_property):
    c = make_customer()
    p = make_property(c["id"])
    a = ok(
        api.post(
            "/activities",
            json={
                "customer_id": c["id"],
                "property_id": p["id"],
                "activity_type": "site_visit",
                "description": "Walked the lot, marked drains",
                "follow_up_on": "2026-01-05",
            },
        ),
        201,
    )
    assert a["created_by_id"] is not None
    other = make_property()
    r = api.post(
        "/activities",
        json={
            "customer_id": c["id"],
            "property_id": other["id"],
            "activity_type": "call",
            "description": "wrong property",
        },
    )
    assert r.status_code == 422

    assert len(ok(api.get(f"/customers/{c['id']}/activities"))) == 1
    due = ok(api.get("/activities/follow-ups"))
    assert [x["id"] for x in due] == [a["id"]]


def test_customer_summary(api, make_customer, make_property):
    c = make_customer()
    make_property(c["id"])
    make_property(c["id"], name="Cabin")
    s = ok(api.get(f"/customers/{c['id']}/summary"))
    assert s["customer"]["id"] == c["id"]
    assert s["counts"]["properties"] == 2
    assert s["unpaid_balance"] == "0.00"
    assert "properties" in s["links"]


def test_property_profile(api, make_property):
    p = make_property(
        driveway_length_ft=120,
        driveway_surface="gravel",
        size_category="medium",
        service_difficulty="difficult",
        estimated_service_minutes=25,
        hazards="Stone wall on the left",
        snow_storage_locations="Pile right of the garage",
    )
    assert p["driveway_surface"] == "gravel"
    r = api.patch(f"/properties/{p['id']}", json={"latitude": 123})
    assert r.status_code == 422
    ok(api.delete(f"/properties/{p['id']}"), 204)
