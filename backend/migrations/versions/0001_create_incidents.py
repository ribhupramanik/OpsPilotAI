import sqlalchemy as sa
from alembic import op

revision = "0001_create_incidents"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "incidents",
        sa.Column(
            "id",
            sa.Uuid(),
            nullable=False,
        ),
        sa.Column(
            "title",
            sa.String(length=255),
            nullable=False,
        ),
        sa.Column(
            "description",
            sa.Text(),
            nullable=True,
        ),
        sa.Column(
            "service_name",
            sa.String(length=100),
            nullable=False,
        ),
        sa.Column(
            "severity",
            sa.String(length=20),
            nullable=False,
        ),
        sa.Column(
            "status",
            sa.String(length=20),
            server_default="open",
            nullable=False,
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "severity IN ('low', 'medium', 'high', 'critical')",
            name=op.f("ck_incidents_valid_severity"),
        ),
        sa.CheckConstraint(
            "status IN ('open', 'investigating', 'resolved')",
            name=op.f("ck_incidents_valid_status"),
        ),
        sa.PrimaryKeyConstraint(
            "id",
            name=op.f("pk_incidents"),
        ),
        schema="opspilot",
    )

    op.create_index(
        op.f("ix_incidents_service_name_status"),
        "incidents",
        ["service_name", "status"],
        unique=False,
        schema="opspilot",
    )

    op.create_index(
        op.f("ix_incidents_created_at"),
        "incidents",
        ["created_at"],
        unique=False,
        schema="opspilot",
    )


def downgrade() -> None:
    op.drop_index(
        op.f("ix_incidents_created_at"),
        table_name="incidents",
        schema="opspilot",
    )

    op.drop_index(
        op.f("ix_incidents_service_name_status"),
        table_name="incidents",
        schema="opspilot",
    )

    op.drop_table(
        "incidents",
        schema="opspilot",
    )
