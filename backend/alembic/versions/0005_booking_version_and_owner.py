"""add a version and an owner to every booking

The version lets the API refuse a change that was made from an outdated copy of the booking. The
owner is the signed-in person, and stays empty while authentication is off.

Both columns can be added while the previous release is still running: it never writes them, and the
database fills in the version.

Revision ID: 0005
Revises: 0004
Create Date: 2026-12-25
"""

import sqlalchemy as sa
from alembic import op

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "bookings", sa.Column("version", sa.Integer(), nullable=False, server_default="1")
    )
    op.add_column("bookings", sa.Column("owner", sa.String(254), nullable=True))


def downgrade() -> None:
    op.drop_column("bookings", "owner")
    op.drop_column("bookings", "version")
