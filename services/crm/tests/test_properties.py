import pytest

from app.addresses import address_key

from .conftest import ok

ADDRESS = {
    "street": "12 Birch Road",
    "street2": "Apt. 2",
    "city": "Burlington",
    "state": "VT",
    "postal_code": "05401",
}


def test_address_key_ignores_formatting():
    a = address_key("12 Birch Road", "Apt. 2", "Burlington", "VT", "05401")
    b = address_key("12  birch rd.", "apartment 2", "BURLINGTON", "vt", "05401-1234")
    assert a == b
    assert a != address_key("12 Birch Rd", "Apt 3", "Burlington", "VT", "05401")
    assert address_key("5 Main St", "#4", "Essex", "VT", "05452") == address_key(
        "5 Main Street", "Unit 4", "Essex", "VT", "05452"
    )


def test_coordinates_required(api, make_customer):
    body = {"customer_id": make_customer()["id"], "name": "Home"} | ADDRESS
    r = api.post("/properties", json=body)
    assert r.status_code == 422
    assert {e["loc"][-1] for e in r.json()["detail"]} == {"latitude", "longitude"}


def test_one_property_per_address(api, make_customer, make_property):
    p = make_property(**ADDRESS)
    assert p["latitude"] == 44.47 and p["longitude"] == -73.21

    # Same address, spelled differently, for another customer.
    r = api.post(
        "/properties",
        json={
            "customer_id": make_customer()["id"],
            "name": "Rental",
            "street": "12 birch rd",
            "street2": "apartment 2",
            "city": "burlington",
            "state": "vt",
            "postal_code": "05401-0001",
            "latitude": 44.47,
            "longitude": -73.21,
        },
    )
    assert r.status_code == 409
    assert str(p["id"]) in r.json()["detail"]

    # Another unit in the same building is a separate property.
    make_property(**ADDRESS | {"street2": "Apt 3"})


def test_update_cannot_take_another_address(api, make_property):
    a = make_property(**ADDRESS)
    b = make_property(street="40 Pine St")
    r = api.patch(f"/properties/{b['id']}", json=ADDRESS)
    assert r.status_code == 409
    assert ok(api.get(f"/properties/{b['id']}"))["street"] == "40 Pine St"

    # Re-saving a property's own address (different spelling) is fine.
    ok(api.patch(f"/properties/{a['id']}", json={"street": "12 Birch Rd"}))
    moved = ok(api.patch(f"/properties/{b['id']}", json={"street": "41 Pine St"}))
    assert moved["street"] == "41 Pine St"


@pytest.mark.parametrize("field", ["latitude", "longitude"])
def test_coordinates_cannot_be_cleared(api, make_property, field):
    p = make_property()
    r = api.patch(f"/properties/{p['id']}", json={field: None})
    assert r.status_code == 422


def test_find_by_address(api, make_property):
    p = make_property(**ADDRESS)
    params = {
        "street": "12 Birch Rd",
        "street2": "apt 2",
        "city": "Burlington",
        "state": "VT",
        "postal_code": "05401",
    }
    assert ok(api.get("/properties/by-address", params=params))["id"] == p["id"]
    r = api.get("/properties/by-address", params=params | {"street2": "apt 9"})
    assert r.status_code == 404
