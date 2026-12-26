"""جدول محفوظات الطالب (user_bookmarks)

Revision ID: c1a2b3d4e5f6
Revises: f88640426147

التثبيت الجديد ينشئ الجدول بـ`create_all`، لكن من يرقّي بـ
`alembic upgrade head` يحتاج هذا الترحيل وإلا انهار زر «⭐ محفوظاتي».
"""
from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "c1a2b3d4e5f6"
down_revision = "f88640426147"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "user_bookmarks",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("user_id", sa.Integer(),
                  sa.ForeignKey("users.id", ondelete="CASCADE"),
                  nullable=False),
        sa.Column("file_id", sa.Integer(),
                  sa.ForeignKey("files.id", ondelete="CASCADE"),
                  nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("user_id", "file_id", name="uq_user_bookmark"),
    )
    op.create_index("ix_user_bookmarks_user_id", "user_bookmarks", ["user_id"])
    op.create_index("ix_user_bookmarks_file_id", "user_bookmarks", ["file_id"])
    op.create_index("ix_user_bookmarks_created_at", "user_bookmarks",
                    ["created_at"])


def downgrade() -> None:
    op.drop_table("user_bookmarks")
