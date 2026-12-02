import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0003_create_investigations"
down_revision = "0002_incident_observations"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "investigations",
        sa.Column(
            "id",
            sa.Uuid(),
            nullable=False,
        ),
        sa.Column(
            "incident_id",
            sa.Uuid(),
            nullable=False,
        ),
        sa.Column(
            "model_name",
            sa.String(length=100),
            nullable=False,
        ),
        sa.Column(
            "incident_context",
            postgresql.JSONB(none_as_null=True),
            nullable=False,
        ),
        sa.Column(
            "status",
            sa.String(length=30),
            nullable=False,
        ),
        sa.Column(
            "report",
            postgresql.JSONB(none_as_null=True),
            nullable=True,
        ),
        sa.Column(
            "evidence",
            postgresql.JSONB(none_as_null=True),
            nullable=False,
        ),
        sa.Column(
            "tool_calls_used",
            sa.Integer(),
            nullable=True,
        ),
        sa.Column(
            "error_code",
            sa.String(length=50),
            nullable=True,
        ),
        sa.Column(
            "error_stage",
            sa.String(length=30),
            nullable=True,
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint(
            "id",
            name=op.f("pk_investigations"),
        ),
        sa.ForeignKeyConstraint(
            ["incident_id"],
            ["opspilot.incidents.id"],
            name=op.f("fk_investigations_incident_id_incidents"),
            ondelete="RESTRICT",
        ),
        sa.CheckConstraint(
            "status IN ('completed', 'insufficient_evidence', 'failed')",
            name=op.f("ck_investigations_valid_status"),
        ),
        sa.CheckConstraint(
            "tool_calls_used BETWEEN 0 AND 2",
            name=op.f("ck_investigations_valid_tool_count"),
        ),
        sa.CheckConstraint(
            (
                "(status IN ('completed', 'insufficient_evidence') "
                "AND report IS NOT NULL "
                "AND tool_calls_used IS NOT NULL "
                "AND error_code IS NULL "
                "AND error_stage IS NULL) "
                "OR "
                "(status = 'failed' "
                "AND report IS NULL "
                "AND tool_calls_used IS NULL "
                "AND error_code IS NOT NULL "
                "AND error_stage IS NOT NULL "
                "AND evidence = '[]'::jsonb)"
            ),
            name=op.f("ck_investigations_valid_outcome"),
        ),
        sa.CheckConstraint(
            (
                "jsonb_typeof(incident_context) = 'object' "
                "AND jsonb_typeof(evidence) = 'array' "
                "AND (report IS NULL OR jsonb_typeof(report) = 'object')"
            ),
            name=op.f("ck_investigations_valid_json_structure"),
        ),
        sa.CheckConstraint(
            ("status != 'completed' OR jsonb_array_length(evidence) > 0"),
            name=op.f("ck_investigations_completed_requires_evidence"),
        ),
        schema="opspilot",
    )

    op.create_index(
        op.f("ix_investigations_incident_id_created_at"),
        "investigations",
        ["incident_id", "created_at"],
        unique=False,
        schema="opspilot",
    )


def downgrade() -> None:
    op.drop_index(
        op.f("ix_investigations_incident_id_created_at"),
        table_name="investigations",
        schema="opspilot",
    )

    op.drop_table(
        "investigations",
        schema="opspilot",
    )
