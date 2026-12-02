import sqlalchemy as sa
from alembic import op

revision = "0002_incident_observations"
down_revision = "0001_create_incidents"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "incidents",
        sa.Column(
            "incident_kind",
            sa.String(length=50),
            nullable=True,
        ),
        schema="opspilot",
    )

    op.add_column(
        "incidents",
        sa.Column(
            "first_observed_at",
            sa.DateTime(timezone=True),
            nullable=True,
        ),
        schema="opspilot",
    )

    op.add_column(
        "incidents",
        sa.Column(
            "last_observed_at",
            sa.DateTime(timezone=True),
            nullable=True,
        ),
        schema="opspilot",
    )

    op.create_check_constraint(
        op.f("ck_incidents_valid_observations"),
        "incidents",
        (
            "(incident_kind IS NULL "
            "AND first_observed_at IS NULL "
            "AND last_observed_at IS NULL) "
            "OR "
            "(incident_kind IS NOT NULL "
            "AND first_observed_at IS NOT NULL "
            "AND last_observed_at IS NOT NULL "
            "AND first_observed_at <= last_observed_at)"
        ),
        schema="opspilot",
    )

    op.create_index(
        "uq_incidents_active_service_kind",
        "incidents",
        ["service_name", "incident_kind"],
        unique=True,
        schema="opspilot",
        postgresql_where=sa.text(
            "incident_kind IS NOT NULL AND status IN ('open', 'investigating')"
        ),
    )


def downgrade() -> None:
    op.drop_index(
        "uq_incidents_active_service_kind",
        table_name="incidents",
        schema="opspilot",
    )

    op.drop_constraint(
        op.f("ck_incidents_valid_observations"),
        "incidents",
        type_="check",
        schema="opspilot",
    )

    op.drop_column(
        "incidents",
        "last_observed_at",
        schema="opspilot",
    )

    op.drop_column(
        "incidents",
        "first_observed_at",
        schema="opspilot",
    )

    op.drop_column(
        "incidents",
        "incident_kind",
        schema="opspilot",
    )
