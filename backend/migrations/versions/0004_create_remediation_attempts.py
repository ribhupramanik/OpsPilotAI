import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0004_create_remediation_attempts"
down_revision = "0003_create_investigations"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "remediation_attempts",
        sa.Column(
            "id",
            sa.Uuid(as_uuid=True),
            nullable=False,
        ),
        sa.Column(
            "investigation_id",
            sa.Uuid(as_uuid=True),
            nullable=False,
        ),
        sa.Column(
            "model_name",
            sa.String(length=100),
            nullable=False,
        ),
        sa.Column(
            "status",
            sa.String(length=30),
            nullable=False,
        ),
        sa.Column(
            "plan",
            postgresql.JSONB(none_as_null=True),
            nullable=True,
        ),
        sa.Column(
            "abstention",
            postgresql.JSONB(none_as_null=True),
            nullable=True,
        ),
        sa.Column(
            "risk_level",
            sa.String(length=10),
            nullable=True,
        ),
        sa.Column(
            "changes_state",
            sa.Boolean(),
            nullable=True,
        ),
        sa.Column(
            "requires_approval",
            sa.Boolean(),
            nullable=True,
        ),
        sa.Column(
            "error_code",
            sa.String(length=50),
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
            name=op.f("pk_remediation_attempts"),
        ),
        sa.ForeignKeyConstraint(
            ["investigation_id"],
            ["opspilot.investigations.id"],
            name=op.f("fk_remediation_attempts_investigation_id_investigations"),
            ondelete="RESTRICT",
        ),
        sa.CheckConstraint(
            "status IN ('planned', 'abstained', 'failed')",
            name=op.f("ck_remediation_attempts_valid_status"),
        ),
        sa.CheckConstraint(
            "("
            "status = 'planned' "
            "AND plan IS NOT NULL "
            "AND abstention IS NULL "
            "AND risk_level IS NOT NULL "
            "AND changes_state IS NOT NULL "
            "AND requires_approval IS NOT NULL "
            "AND error_code IS NULL"
            ") OR ("
            "status = 'abstained' "
            "AND plan IS NULL "
            "AND abstention IS NOT NULL "
            "AND risk_level IS NULL "
            "AND changes_state IS NULL "
            "AND requires_approval IS NULL "
            "AND error_code IS NULL"
            ") OR ("
            "status = 'failed' "
            "AND plan IS NULL "
            "AND abstention IS NULL "
            "AND risk_level IS NULL "
            "AND changes_state IS NULL "
            "AND requires_approval IS NULL "
            "AND error_code IS NOT NULL"
            ")",
            name=op.f("ck_remediation_attempts_valid_outcome"),
        ),
        sa.CheckConstraint(
            "(plan IS NULL OR jsonb_typeof(plan) = 'object') "
            "AND "
            "(abstention IS NULL OR "
            "jsonb_typeof(abstention) = 'object')",
            name=op.f("ck_remediation_attempts_valid_json_structure"),
        ),
        sa.CheckConstraint(
            "risk_level IS NULL OR risk_level IN ('low', 'medium', 'high')",
            name=op.f("ck_remediation_attempts_valid_risk_level"),
        ),
        sa.CheckConstraint(
            "changes_state IS NOT TRUE OR requires_approval IS TRUE",
            name=op.f("ck_remediation_attempts_state_change_requires_approval"),
        ),
        schema="opspilot",
    )

    op.create_index(
        "ix_remediation_attempts_investigation_id_created_at",
        "remediation_attempts",
        ["investigation_id", "created_at"],
        unique=False,
        schema="opspilot",
    )


def downgrade() -> None:
    op.drop_index(
        "ix_remediation_attempts_investigation_id_created_at",
        table_name="remediation_attempts",
        schema="opspilot",
    )

    op.drop_table(
        "remediation_attempts",
        schema="opspilot",
    )
