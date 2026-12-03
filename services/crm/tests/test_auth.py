from .conftest import PASSWORD, login, ok


def test_health_is_open(anon):
    assert ok(anon.get("/health")) == {"status": "ok"}


def test_everything_else_needs_a_token(anon):
    assert anon.get("/customers").status_code == 401
    assert anon.get("/dashboard").status_code == 401
    r = anon.get("/customers", headers={"Authorization": "Bearer nope"})
    assert r.status_code == 401


def test_wrong_password(anon):
    r = anon.post(
        "/auth/login", json={"email": "admin@example.com", "password": "wrong-pass"}
    )
    assert r.status_code == 401
    r = anon.post("/auth/login", json={"email": "who@example.com", "password": "x"})
    assert r.status_code == 401


def test_me_and_logout(api):
    me = ok(api.get("/auth/me"))
    assert me["email"] == "admin@example.com"
    assert me["is_admin"] is True
    assert "password_hash" not in me
    ok(api.post("/auth/logout"), 204)
    assert api.get("/auth/me").status_code == 401


def test_admin_manages_users(api, anon):
    user = ok(
        api.post(
            "/users",
            json={
                "email": "Crew@Example.com",
                "full_name": "Crew Lead",
                "password": "plow-all-night",
            },
        ),
        201,
    )
    assert user["email"] == "crew@example.com"
    assert user["is_admin"] is False
    r = api.post(
        "/users",
        json={"email": "crew@example.com", "full_name": "X", "password": "a" * 12},
    )
    assert r.status_code == 409

    token = login(anon, "crew@example.com", "plow-all-night")
    crew = {"Authorization": f"Bearer {token}"}
    assert anon.get("/customers", headers=crew).status_code == 200
    assert anon.get("/users", headers=crew).status_code == 403

    # Deactivating a user ends their sessions and blocks login.
    ok(api.patch(f"/users/{user['id']}", json={"is_active": False}))
    assert anon.get("/customers", headers=crew).status_code == 401
    r = anon.post(
        "/auth/login",
        json={"email": "crew@example.com", "password": "plow-all-night"},
    )
    assert r.status_code == 401


def test_change_password(api, anon):
    r = api.post(
        "/auth/password",
        json={"current_password": "not it at all", "new_password": "a" * 12},
    )
    assert r.status_code in (400, 401, 403)
    ok(
        api.post(
            "/auth/password",
            json={"current_password": PASSWORD, "new_password": "brand new secret"},
        ),
        204,
    )
    login(anon, "admin@example.com", "brand new secret")
