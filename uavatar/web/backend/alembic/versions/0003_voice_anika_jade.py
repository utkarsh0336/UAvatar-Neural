"""UAV-037: voices renamed Maya -> Anika (Indian English), Jessica -> Jade (American English); saved choices kept.

Revision ID: 0003
Revises: 0002
"""
from alembic import op

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None


def _swap(old: tuple, new: tuple):
    op.drop_constraint("ck_prefs_voice", "user_preferences", type_="check")
    op.execute(f"update user_preferences set voice = case voice when '{old[0]}' then '{new[0]}' else '{new[1]}' end")
    op.alter_column("user_preferences", "voice", server_default=new[1])
    op.create_check_constraint("ck_prefs_voice", "user_preferences", f"voice in ('{new[0]}','{new[1]}')")


def upgrade():
    _swap(("maya", "jessica"), ("anika", "jade"))


def downgrade():
    _swap(("anika", "jade"), ("maya", "jessica"))
