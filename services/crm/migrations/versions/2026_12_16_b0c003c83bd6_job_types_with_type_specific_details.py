"""job types with type-specific details

Every job gets a type. Snow, excavation and retaining wall jobs get a details
table each. A job's snow event and measured depth move to job_snow_details.

Existing jobs get a type from their storm, depth or the services on them.

Revision ID: b0c003c83bd6
Revises: 5c1e7a9d42b3
Create Date: 2026-12-16 20:56:34

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "b0c003c83bd6"
down_revision: str | None = "5c1e7a9d42b3"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

JOB_TYPES = (
    "snow",
    "excavation",
    "retaining_wall",
    "hardscape",
    "land_clearing",
    "grading",
    "hauling",
    "other",
)


def job_type_enum() -> sa.Enum:
    return sa.Enum(
        *JOB_TYPES,
        name="job_type",
        native_enum=False,
        create_constraint=True,
        length=30,
    )


# Service category -> job type, for typing existing jobs. First match wins.
CATEGORY_TYPES = [
    (
        "snow",
        (
            "snow_plowing",
            "shoveling",
            "salting",
            "snowblowing",
            "vehicle_cleanoff",
            "driveway_staking",
        ),
    ),
    ("excavation", ("site_preparation",)),
    ("land_clearing", ("land_clearing",)),
    ("grading", ("land_grading",)),
    ("hauling", ("dump_trailer", "material_delivery")),
]


def upgrade() -> None:
    op.add_column("jobs", sa.Column("job_type", job_type_enum(), nullable=True))

    # Type existing jobs.
    op.execute(
        "UPDATE jobs SET job_type = 'snow' "
        "WHERE snow_event_id IS NOT NULL OR measured_depth_in IS NOT NULL"
    )
    for job_type, categories in CATEGORY_TYPES:
        op.execute(
            sa.text(
                "UPDATE jobs SET job_type = :job_type WHERE job_type IS NULL "
                "AND EXISTS (SELECT 1 FROM job_items ji "
                "JOIN services s ON s.id = ji.service_id "
                "WHERE ji.job_id = jobs.id AND s.category IN :categories)"
            ).bindparams(
                sa.bindparam("categories", expanding=True),
                job_type=job_type,
                categories=list(categories),
            )
        )
    op.execute("UPDATE jobs SET job_type = 'other' WHERE job_type IS NULL")
    op.alter_column("jobs", "job_type", nullable=False)
    op.create_index(op.f("ix_jobs_job_type"), "jobs", ["job_type"], unique=False)
    op.create_unique_constraint(op.f("uq_jobs_id"), "jobs", ["id", "job_type"])

    op.create_table(
        "job_excavation_details",
        sa.Column("job_id", sa.Integer(), nullable=False),
        sa.Column(
            "job_type", job_type_enum(), server_default="excavation", nullable=False
        ),
        sa.Column("purpose", sa.String(length=200), nullable=True),
        sa.Column("dig_safe_ticket", sa.String(length=50), nullable=True),
        sa.Column("length_ft", sa.Numeric(precision=7, scale=2), nullable=True),
        sa.Column("width_ft", sa.Numeric(precision=7, scale=2), nullable=True),
        sa.Column("depth_ft", sa.Numeric(precision=7, scale=2), nullable=True),
        sa.Column("volume_cu_yd", sa.Numeric(precision=8, scale=2), nullable=True),
        sa.Column(
            "soil_type",
            sa.Enum(
                "topsoil",
                "clay",
                "sand",
                "gravel",
                "ledge",
                "mixed",
                name="soil_type",
                native_enum=False,
                create_constraint=True,
                length=30,
            ),
            nullable=True,
        ),
        sa.Column("haul_off_loads", sa.Integer(), nullable=True),
        sa.CheckConstraint(
            "job_type = 'excavation'",
            name=op.f("ck_job_excavation_details_job_type_matches"),
        ),
        sa.CheckConstraint(
            "depth_ft IS NULL OR depth_ft >= 0",
            name=op.f("ck_job_excavation_details_depth_ft_not_negative"),
        ),
        sa.CheckConstraint(
            "haul_off_loads IS NULL OR haul_off_loads >= 0",
            name=op.f("ck_job_excavation_details_haul_off_loads_not_negative"),
        ),
        sa.CheckConstraint(
            "length_ft IS NULL OR length_ft >= 0",
            name=op.f("ck_job_excavation_details_length_ft_not_negative"),
        ),
        sa.CheckConstraint(
            "volume_cu_yd IS NULL OR volume_cu_yd >= 0",
            name=op.f("ck_job_excavation_details_volume_cu_yd_not_negative"),
        ),
        sa.CheckConstraint(
            "width_ft IS NULL OR width_ft >= 0",
            name=op.f("ck_job_excavation_details_width_ft_not_negative"),
        ),
        sa.ForeignKeyConstraint(
            ["job_id", "job_type"],
            ["jobs.id", "jobs.job_type"],
            name=op.f("fk_job_excavation_details_job_id_jobs"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("job_id", name=op.f("pk_job_excavation_details")),
    )
    op.create_table(
        "job_retaining_wall_details",
        sa.Column("job_id", sa.Integer(), nullable=False),
        sa.Column(
            "job_type", job_type_enum(), server_default="retaining_wall", nullable=False
        ),
        sa.Column("length_ft", sa.Numeric(precision=7, scale=2), nullable=True),
        sa.Column("height_ft", sa.Numeric(precision=7, scale=2), nullable=True),
        sa.Column(
            "material",
            sa.Enum(
                "segmental_block",
                "natural_stone",
                "boulder",
                "poured_concrete",
                "timber",
                "other",
                name="wall_material",
                native_enum=False,
                create_constraint=True,
                length=30,
            ),
            nullable=True,
        ),
        sa.Column("block_product", sa.String(length=200), nullable=True),
        sa.Column("block_count", sa.Integer(), nullable=True),
        sa.Column("has_cap", sa.Boolean(), nullable=True),
        sa.Column("has_drain_pipe", sa.Boolean(), nullable=True),
        sa.Column("geogrid_layers", sa.Integer(), nullable=True),
        sa.Column("engineered", sa.Boolean(), nullable=True),
        sa.CheckConstraint(
            "job_type = 'retaining_wall'",
            name=op.f("ck_job_retaining_wall_details_job_type_matches"),
        ),
        sa.CheckConstraint(
            "block_count IS NULL OR block_count >= 0",
            name=op.f("ck_job_retaining_wall_details_block_count_not_negative"),
        ),
        sa.CheckConstraint(
            "geogrid_layers IS NULL OR geogrid_layers >= 0",
            name=op.f("ck_job_retaining_wall_details_geogrid_layers_not_negative"),
        ),
        sa.CheckConstraint(
            "height_ft IS NULL OR height_ft >= 0",
            name=op.f("ck_job_retaining_wall_details_height_ft_not_negative"),
        ),
        sa.CheckConstraint(
            "length_ft IS NULL OR length_ft >= 0",
            name=op.f("ck_job_retaining_wall_details_length_ft_not_negative"),
        ),
        sa.ForeignKeyConstraint(
            ["job_id", "job_type"],
            ["jobs.id", "jobs.job_type"],
            name=op.f("fk_job_retaining_wall_details_job_id_jobs"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("job_id", name=op.f("pk_job_retaining_wall_details")),
    )
    op.create_table(
        "job_snow_details",
        sa.Column("job_id", sa.Integer(), nullable=False),
        sa.Column("job_type", job_type_enum(), server_default="snow", nullable=False),
        sa.Column("snow_event_id", sa.Integer(), nullable=True),
        sa.Column("measured_depth_in", sa.Numeric(precision=5, scale=2), nullable=True),
        sa.Column("visit_number", sa.Integer(), nullable=True),
        sa.Column("salt_lbs", sa.Numeric(precision=8, scale=2), nullable=True),
        sa.Column("ice_present", sa.Boolean(), nullable=True),
        sa.CheckConstraint(
            "job_type = 'snow'", name=op.f("ck_job_snow_details_job_type_matches")
        ),
        sa.CheckConstraint(
            "measured_depth_in IS NULL OR measured_depth_in >= 0",
            name=op.f("ck_job_snow_details_measured_depth_in_not_negative"),
        ),
        sa.CheckConstraint(
            "salt_lbs IS NULL OR salt_lbs >= 0",
            name=op.f("ck_job_snow_details_salt_lbs_not_negative"),
        ),
        sa.CheckConstraint(
            "visit_number IS NULL OR visit_number >= 1",
            name=op.f("ck_job_snow_details_visit_number_positive"),
        ),
        sa.ForeignKeyConstraint(
            ["job_id", "job_type"],
            ["jobs.id", "jobs.job_type"],
            name=op.f("fk_job_snow_details_job_id_jobs"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["snow_event_id"],
            ["snow_events.id"],
            name=op.f("fk_job_snow_details_snow_event_id_snow_events"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("job_id", name=op.f("pk_job_snow_details")),
    )
    op.create_index(
        op.f("ix_job_snow_details_snow_event_id"),
        "job_snow_details",
        ["snow_event_id"],
        unique=False,
    )

    # Move each job's storm and measured depth to its snow details.
    op.execute(
        "INSERT INTO job_snow_details (job_id, job_type, snow_event_id, "
        "measured_depth_in) "
        "SELECT id, job_type, snow_event_id, measured_depth_in FROM jobs "
        "WHERE job_type = 'snow'"
    )
    op.execute(
        "INSERT INTO job_excavation_details (job_id, job_type) "
        "SELECT id, job_type FROM jobs WHERE job_type = 'excavation'"
    )

    op.drop_index(op.f("ix_jobs_snow_event_id"), table_name="jobs")
    op.drop_constraint(
        op.f("fk_jobs_snow_event_id_snow_events"), "jobs", type_="foreignkey"
    )
    op.drop_constraint(op.f("ck_jobs_depth_not_negative"), "jobs", type_="check")
    op.drop_column("jobs", "measured_depth_in")
    op.drop_column("jobs", "snow_event_id")


def downgrade() -> None:
    op.add_column("jobs", sa.Column("snow_event_id", sa.Integer(), nullable=True))
    op.add_column(
        "jobs",
        sa.Column("measured_depth_in", sa.Numeric(precision=5, scale=2), nullable=True),
    )
    op.create_check_constraint(
        op.f("ck_jobs_depth_not_negative"),
        "jobs",
        "measured_depth_in IS NULL OR measured_depth_in >= 0",
    )
    op.create_foreign_key(
        op.f("fk_jobs_snow_event_id_snow_events"),
        "jobs",
        "snow_events",
        ["snow_event_id"],
        ["id"],
        ondelete="RESTRICT",
    )
    op.create_index(
        op.f("ix_jobs_snow_event_id"), "jobs", ["snow_event_id"], unique=False
    )
    op.execute(
        "UPDATE jobs SET snow_event_id = d.snow_event_id, "
        "measured_depth_in = d.measured_depth_in "
        "FROM job_snow_details d WHERE d.job_id = jobs.id"
    )
    op.drop_index(
        op.f("ix_job_snow_details_snow_event_id"), table_name="job_snow_details"
    )
    op.drop_table("job_snow_details")
    op.drop_table("job_retaining_wall_details")
    op.drop_table("job_excavation_details")
    op.drop_constraint(op.f("uq_jobs_id"), "jobs", type_="unique")
    op.drop_index(op.f("ix_jobs_job_type"), table_name="jobs")
    op.drop_column("jobs", "job_type")
