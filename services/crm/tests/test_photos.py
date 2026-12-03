import io

from PIL import Image

from .conftest import ok


def png_bytes() -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (8, 8), "white").save(buf, "PNG")
    return buf.getvalue()


def test_upload_view_and_delete(api, make_property):
    from app import storage

    p = make_property()
    photo = ok(
        api.post(
            f"/properties/{p['id']}/photos",
            files={"file": ("driveway.png", png_bytes(), "image/png")},
            data={"category": "hazard", "caption": "Hidden culvert"},
        ),
        201,
    )
    assert photo["category"] == "hazard"
    assert photo["original_filename"] == "driveway.png"
    assert photo["content_type"] == "image/png"
    assert photo["file_url"] == f"/photos/{photo['id']}/file"

    (stored,) = (storage.PHOTO_DIR / f"property-{p['id']}").glob("*.png")

    r = api.get(photo["file_url"])
    assert r.status_code == 200
    assert r.content == png_bytes()

    listed = ok(api.get(f"/properties/{p['id']}/photos", params={"category": "hazard"}))
    assert [x["id"] for x in listed] == [photo["id"]]
    assert (
        ok(api.get(f"/properties/{p['id']}/photos", params={"category": "damage"}))
        == []
    )

    ok(api.patch(f"/photos/{photo['id']}", json={"caption": "Culvert, left side"}))
    assert api.delete(f"/properties/{p['id']}").status_code == 409

    ok(api.delete(f"/photos/{photo['id']}"), 204)
    assert not stored.exists()


def test_rejects_non_images(api, make_property):
    p = make_property()
    r = api.post(
        f"/properties/{p['id']}/photos",
        files={"file": ("notes.png", b"not really a picture", "image/png")},
    )
    assert r.status_code == 422
    assert ok(api.get(f"/properties/{p['id']}/photos")) == []
