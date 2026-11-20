"""主动呼唤记录表(方案文档 §1.1)。

Revision ID: 0002_proactive
Revises: 0001_initial
Create Date: 2026-11-17

沿用 0001 的做法:create_all 只会创建缺失的表(checkfirst),
对已跑过 0001 的库等价于「只建 proactive_invitations」,与模型定义零漂移。
"""

from alembic import op
from app.models import Base
from app.models.proactive import ProactiveInvitation

# revision identifiers, used by Alembic.
revision = "0002_proactive"
down_revision = "0001_initial"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    Base.metadata.create_all(bind=bind)


def downgrade() -> None:
    bind = op.get_bind()
    ProactiveInvitation.__table__.drop(bind=bind)
