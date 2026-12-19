"""Reject negative predicted values in new prediction rows

Revision ID: 0002
Revises: 0001

Public estimates are floored at EUR 0 (output rule nonnegative_floor_v1). The
constraint is NOT VALID so it guards new rows without rewriting stored history.
"""

from alembic import op

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def upgrade():
    op.create_check_constraint(
        op.f("ck_predictions_nonnegative_prediction"),
        "predictions",
        "predicted_value_eur >= 0",
        postgresql_not_valid=True,
    )


def downgrade():
    op.drop_constraint(op.f("ck_predictions_nonnegative_prediction"), "predictions", type_="check")
