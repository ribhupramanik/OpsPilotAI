from sqlalchemy import (
    CheckConstraint,
    Column,
    ForeignKey,
    Index,
    Integer,
    MetaData,
    String,
    Table,
    UniqueConstraint,
)
from sqlalchemy.orm import DeclarativeBase

from app.models.base import Base


def test_base_inherits_sqlalchemy_declarative_base():
    assert issubclass(Base, DeclarativeBase)
    assert isinstance(Base.metadata, MetaData)


def test_base_uses_opspilot_schema():
    assert Base.metadata.schema == "opspilot"


def test_base_defines_constraint_naming_convention():
    assert Base.metadata.naming_convention == {
        "pk": "pk_%(table_name)s",
        "fk": ("fk_%(table_name)s_%(column_0_N_name)s_%(referred_table_name)s"),
        "uq": "uq_%(table_name)s_%(column_0_N_name)s",
        "ix": "ix_%(table_name)s_%(column_0_N_name)s",
        "ck": "ck_%(table_name)s_%(constraint_name)s",
    }


def test_metadata_generates_deterministic_constraint_names():
    metadata = MetaData(
        schema=Base.metadata.schema,
        naming_convention=Base.metadata.naming_convention,
    )

    parent = Table(
        "parent",
        metadata,
        Column("id", Integer, primary_key=True),
    )

    child = Table(
        "child",
        metadata,
        Column("id", Integer, primary_key=True),
        Column(
            "parent_id",
            Integer,
            ForeignKey("opspilot.parent.id"),
            nullable=False,
        ),
        Column("external_id", String(100), nullable=False),
        Column("status", String(50), nullable=False),
        Column("amount", Integer, nullable=False),
        UniqueConstraint("external_id", "parent_id"),
        CheckConstraint(
            "amount >= 0",
            name="non_negative_amount",
        ),
    )

    index = Index(
        None,
        child.c.status,
        child.c.parent_id,
    )

    unique_constraint = next(
        constraint
        for constraint in child.constraints
        if isinstance(constraint, UniqueConstraint)
    )

    check_constraint = next(
        constraint
        for constraint in child.constraints
        if isinstance(constraint, CheckConstraint)
    )

    foreign_key_constraint = next(iter(child.foreign_key_constraints))

    assert parent.schema == "opspilot"
    assert child.schema == "opspilot"

    assert parent.primary_key.name == "pk_parent"
    assert child.primary_key.name == "pk_child"

    assert foreign_key_constraint.name == "fk_child_parent_id_parent"

    assert unique_constraint.name == "uq_child_external_id_parent_id"

    assert check_constraint.name == "ck_child_non_negative_amount"

    assert index.name == "ix_child_status_parent_id"
