from datetime import date, timedelta

from .conftest import ok

TIERS = [
    {"min_depth_in": "2", "max_depth_in": "6", "rate": "50"},
    {"min_depth_in": "6", "rate": "80"},
]


def test_starter_services(services):
    assert len(services) == 12
    assert "land_grading" in services


def test_service_names_are_unique(api):
    body = {
        "name": "Snow plowing",
        "category": "snow_plowing",
        "billing_unit": "per_storm",
    }
    assert api.post("/services", json=body).status_code == 409


def test_tiers_must_not_overlap(api, make_property, services):
    p = make_property()
    r = api.post(
        "/quotes",
        json={
            "property_id": p["id"],
            "title": "Bad tiers",
            "items": [
                {
                    "service_id": services["snow_plowing"],
                    "tiers": [
                        {"min_depth_in": "0", "max_depth_in": "6", "rate": "1"},
                        {"min_depth_in": "4", "rate": "2"},
                    ],
                }
            ],
        },
    )
    assert r.status_code == 422
    # A line needs a price or tiers, not both or neither.
    r = api.post(
        "/quotes",
        json={
            "property_id": p["id"],
            "title": "No price",
            "items": [{"service_id": services["salting"]}],
        },
    )
    assert r.status_code == 422


def test_quote_to_agreement(api, make_customer, make_property, services):
    c = make_customer()
    p = make_property(c["id"])
    quote = ok(
        api.post(
            "/quotes",
            json={
                "property_id": p["id"],
                "title": "Snow season",
                "expires_on": str(date.today() + timedelta(days=30)),
                "items": [
                    {"service_id": services["snow_plowing"], "tiers": TIERS},
                    {
                        "service_id": services["driveway_staking"],
                        "quantity": "12",
                        "unit_price": "3.50",
                    },
                ],
            },
        ),
        201,
    )
    assert quote["status"] == "draft"
    assert quote["customer_id"] == c["id"]
    assert quote["fixed_total"] == "42.00"
    assert quote["items"][0]["line_total"] is None  # priced per storm
    assert quote["items"][1]["billing_unit"] == "per_unit"

    sent = ok(api.patch(f"/quotes/{quote['id']}", json={"status": "sent"}))
    assert sent["sent_on"] == str(date.today())
    assert ok(api.get(f"/customers/{c['id']}"))["status"] == "quoted"

    r = api.patch(f"/quotes/{quote['id']}", json={"status": "accepted"})
    assert r.status_code == 409  # accepting goes through /accept

    agreement = ok(
        api.post(
            f"/quotes/{quote['id']}/accept",
            json={"activation_depth_in": "2", "billing_method": "per_storm"},
        )
    )
    assert agreement["status"] == "active"
    assert agreement["quote_id"] == quote["id"]
    assert agreement["customer_id"] == c["id"]
    prices = {x["service_id"]: x for x in agreement["current_prices"]}
    assert len(prices[services["snow_plowing"]]["tiers"]) == 2
    assert prices[services["driveway_staking"]]["rate"] == "3.50"

    quote = ok(api.get(f"/quotes/{quote['id']}"))
    assert quote["status"] == "accepted"
    assert quote["accepted_on"] == str(date.today())
    assert quote["agreement_id"] == agreement["id"]
    assert ok(api.get(f"/customers/{c['id']}"))["status"] == "active"

    # An accepted quote is history; it can't be edited or accepted twice.
    r = api.patch(f"/quotes/{quote['id']}", json={"title": "changed"})
    assert r.status_code == 409
    assert api.post(f"/quotes/{quote['id']}/accept", json={}).status_code == 409
    assert api.delete(f"/quotes/{quote['id']}").status_code == 409


def test_draft_quote_edit_and_delete(api, make_property, services):
    p = make_property()
    q = ok(api.post("/quotes", json={"property_id": p["id"], "title": "Grading"}), 201)
    q = ok(
        api.patch(
            f"/quotes/{q['id']}",
            json={
                "items": [
                    {
                        "service_id": services["land_grading"],
                        "quantity": "6",
                        "unit_price": "95",
                    }
                ]
            },
        )
    )
    assert q["fixed_total"] == "570.00"
    ok(api.patch(f"/quotes/{q['id']}", json={"status": "declined"}))
    assert ok(api.get(f"/quotes/{q['id']}"))["closed_on"] == str(date.today())
    q2 = ok(api.post("/quotes", json={"property_id": p["id"], "title": "x"}), 201)
    ok(api.delete(f"/quotes/{q2['id']}"), 204)


def test_price_preview(api, plow_agreement, services):
    a = plow_agreement()
    plow, salt = services["snow_plowing"], services["salting"]

    def price(service_id, depth=None):
        params = {"service_id": service_id}
        if depth is not None:
            params["depth_in"] = depth
        return api.get(f"/agreements/{a['id']}/price", params=params)

    assert ok(price(plow, "1.5"))["unit_price"] == "0.00"  # below activation
    assert ok(price(plow, "2"))["unit_price"] == "45.00"
    assert ok(price(plow, "6"))["unit_price"] == "65.00"  # min <= depth < max
    assert ok(price(plow, "20"))["unit_price"] == "90.00"
    assert ok(price(salt, "3"))["unit_price"] == "25.00"
    assert price(plow).status_code == 422  # depth needed
    assert price(services["land_grading"], "3").status_code == 422  # no price


def test_price_change_keeps_history(api, plow_agreement, services):
    a = plow_agreement()
    salt = services["salting"]
    tomorrow = date.today() + timedelta(days=1)
    a = ok(
        api.post(
            f"/agreements/{a['id']}/prices",
            json={"service_id": salt, "rate": "30", "effective_from": str(tomorrow)},
        ),
        201,
    )
    history = ok(
        api.get(
            f"/agreements/{a['id']}/prices",
            params={"history": "true", "service_id": salt},
        )
    )
    assert [(h["rate"], h["effective_to"]) for h in history] == [
        ("25.00", str(date.today())),
        ("30.00", None),
    ]

    def rate(on):
        r = api.get(
            f"/agreements/{a['id']}/price",
            params={"service_id": salt, "on": str(on), "depth_in": "3"},
        )
        return ok(r)["unit_price"]

    assert rate(date.today()) == "25.00"
    assert rate(tomorrow) == "30.00"

    # A new price can't start on or before an existing one.
    r = api.post(
        f"/agreements/{a['id']}/prices",
        json={"service_id": salt, "rate": "31", "effective_from": str(tomorrow)},
    )
    assert r.status_code == 409


def test_agreement_is_independent_of_quote(api, make_property, services):
    p = make_property()
    q = ok(
        api.post(
            "/quotes",
            json={
                "property_id": p["id"],
                "title": "Salt",
                "items": [{"service_id": services["salting"], "unit_price": "20"}],
            },
        ),
        201,
    )
    a = ok(api.post(f"/quotes/{q['id']}/accept", json={}))
    # A later quote for the same property doesn't change accepted pricing.
    ok(
        api.post(
            "/quotes",
            json={
                "property_id": p["id"],
                "title": "Salt, next year",
                "items": [{"service_id": services["salting"], "unit_price": "35"}],
            },
        ),
        201,
    )
    a = ok(api.get(f"/agreements/{a['id']}"))
    assert a["current_prices"][0]["rate"] == "20.00"
