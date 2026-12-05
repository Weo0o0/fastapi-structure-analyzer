"""create authors and books

Revision ID: 0001
Revises:
Create Date: 2026-11-01
"""
revision = "0001"
down_revision = None

from alembic import op
import sqlalchemy as sa


def upgrade():
    op.create_table(
        "authors",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("name", sa.String(), nullable=False, unique=True),
    )
    op.create_table(
        "books",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("title", sa.String(), nullable=False),
        sa.Column("isbn", sa.String(), unique=True),
        sa.Column("author_id", sa.Integer(), sa.ForeignKey("authors.id")),
    )


def downgrade():
    op.drop_table("books")
    op.drop_table("authors")
