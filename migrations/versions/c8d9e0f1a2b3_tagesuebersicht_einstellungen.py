"""Tabelle notification_settings für die tägliche Übersicht (8 Uhr, Slack/E-Mail).

Revision ID: c8d9e0f1a2b3
Revises: b5c6d7e8f9a0
Create Date: 2026-12-07

Was passiert?
    Neue Tabelle mit den persönlichen Einstellungen zur täglichen Übersicht. Keine
    Datenübernahme nötig: ohne Zeile gelten die Standardwerte (Slack an, E-Mail aus).
"""

import sqlalchemy as sa
from alembic import op

revision = "c8d9e0f1a2b3"
down_revision = "b5c6d7e8f9a0"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "notification_settings",
        sa.Column(
            "user_id",
            sa.Integer(),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column("daily_digest", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("digest_slack", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("digest_email", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("digest_weekends", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("digest_empty_days", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("last_digest_on", sa.Date(), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=True),
    )


def downgrade() -> None:
    op.drop_table("notification_settings")
