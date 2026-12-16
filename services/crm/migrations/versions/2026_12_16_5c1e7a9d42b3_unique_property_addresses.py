"""unique property addresses, required coordinates, customers never deleted

Revision ID: 5c1e7a9d42b3
Revises: 0a38938b12ea
Create Date: 2026-12-16 17:45:00

"""

import re
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "5c1e7a9d42b3"
down_revision: str | None = "0a38938b12ea"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


# Frozen copy of app/addresses.py as of this migration.
ABBREVIATIONS = {
    "street": "st",
    "road": "rd",
    "avenue": "ave",
    "av": "ave",
    "drive": "dr",
    "lane": "ln",
    "court": "ct",
    "circle": "cir",
    "boulevard": "blvd",
    "place": "pl",
    "terrace": "ter",
    "parkway": "pkwy",
    "highway": "hwy",
    "route": "rte",
    "square": "sq",
    "trail": "trl",
    "extension": "ext",
    "north": "n",
    "south": "s",
    "east": "e",
    "west": "w",
    "northeast": "ne",
    "northwest": "nw",
    "southeast": "se",
    "southwest": "sw",
    "apartment": "apt",
    "suite": "ste",
    "building": "bldg",
    "floor": "fl",
}


def _words(value):
    text = (value or "").lower().replace("#", " unit ")
    words = re.sub(r"[^\w\s]", " ", text).split()
    return " ".join(ABBREVIATIONS.get(w, w) for w in words)


def _postal_code(value):
    code = re.sub(r"[\s-]", "", value.lower())
    match = re.match(r"^(\d{5})(\d{4})?$", code)
    return match.group(1) if match else code


def _address_key(street, street2, city, state, postal_code):
    return "|".join(
        [
            _words(street),
            _words(street2),
            _words(city),
            _words(state),
            _postal_code(postal_code),
        ]
    )


PREVENT_CUSTOMER_DELETE = """
CREATE FUNCTION prevent_customer_delete() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION 'customers cannot be deleted; set the status to inactive or lost'
        USING ERRCODE = 'restrict_violation';
END
$$;

CREATE TRIGGER customers_no_delete
BEFORE DELETE ON customers
FOR EACH ROW EXECUTE FUNCTION prevent_customer_delete();
"""


def upgrade() -> None:
    conn = op.get_bind()

    # Every property needs map coordinates for route planning.
    missing = conn.scalars(
        sa.text(
            "SELECT id FROM properties "
            "WHERE latitude IS NULL OR longitude IS NULL ORDER BY id"
        )
    ).all()
    if missing:
        raise RuntimeError(
            "Add latitude and longitude to these properties before upgrading: "
            + ", ".join(map(str, missing))
        )

    # One property per address.
    op.add_column("properties", sa.Column("address_key", sa.String(800)))
    rows = conn.execute(
        sa.text("SELECT id, street, street2, city, state, postal_code FROM properties")
    ).all()
    by_key: dict[str, list[int]] = {}
    for row in rows:
        key = _address_key(*row[1:])
        by_key.setdefault(key, []).append(row.id)
        conn.execute(
            sa.text("UPDATE properties SET address_key = :key WHERE id = :id"),
            {"key": key, "id": row.id},
        )
    duplicates = [ids for ids in by_key.values() if len(ids) > 1]
    if duplicates:
        raise RuntimeError(
            "These properties share an address; merge them or correct the address "
            "before upgrading: " + "; ".join(", ".join(map(str, d)) for d in duplicates)
        )

    op.alter_column("properties", "address_key", nullable=False)
    op.alter_column("properties", "latitude", nullable=False)
    op.alter_column("properties", "longitude", nullable=False)
    op.create_unique_constraint(
        op.f("uq_properties_address_key"), "properties", ["address_key"]
    )

    # Customers are kept forever.
    op.execute(PREVENT_CUSTOMER_DELETE)


def downgrade() -> None:
    op.execute("DROP TRIGGER IF EXISTS customers_no_delete ON customers")
    op.execute("DROP FUNCTION IF EXISTS prevent_customer_delete()")
    op.drop_constraint(op.f("uq_properties_address_key"), "properties", type_="unique")
    op.alter_column("properties", "longitude", nullable=True)
    op.alter_column("properties", "latitude", nullable=True)
    op.drop_column("properties", "address_key")
