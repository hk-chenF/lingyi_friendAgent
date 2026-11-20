"""初始全量 schema（一期全部表）。

Revision ID: 0001_initial
Revises:
Create Date: 2026-11-05

初始建表直接复用 ORM 元数据（Base.metadata.create_all）而非手写 DDL，
保证迁移产物与模型定义零漂移；pgvector 扩展已由 env.py 在连接时幂等创建。
后续增量变更走正常的 autogenerate diff（alembic revision --autogenerate）。
"""

from alembic import op
from app.models import Base

# revision identifiers, used by Alembic.
revision = "0001_initial"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    Base.metadata.create_all(bind=bind)


def downgrade() -> None:
    bind = op.get_bind()
    Base.metadata.drop_all(bind=bind)
