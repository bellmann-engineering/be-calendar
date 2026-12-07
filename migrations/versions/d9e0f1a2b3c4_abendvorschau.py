"""Abend-Vorschau "morgen steht an" (17:30): Schalter und Versanddatum.

Revision ID: d9e0f1a2b3c4
Revises: c8d9e0f1a2b3
Create Date: 2026-12-07

Was passiert?
    notification_settings bekommt ``evening_preview`` (Standard an, wie die
    Morgen-Übersicht) und ``last_preview_on`` (verhindert doppelten Versand).
"""

import sqlalchemy as sa
from alembic import op

revision = "d9e0f1a2b3c4"
down_revision = "c8d9e0f1a2b3"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "notification_settings",
        sa.Column("evening_preview", sa.Boolean(), nullable=False, server_default=sa.true()),
    )
    op.add_column("notification_settings", sa.Column("last_preview_on", sa.Date(), nullable=True))


def downgrade() -> None:
    op.drop_column("notification_settings", "last_preview_on")
    op.drop_column("notification_settings", "evening_preview")
