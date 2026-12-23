"""Cars, rentals and employees, with the rules the database enforces itself."""

import sqlalchemy as sa
from alembic import op

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "cars",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("model", sa.String(100), nullable=False),
        sa.Column("year", sa.Integer, nullable=False),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column("maintenance_until", sa.Date),
        sa.Column("deleted_at", sa.DateTime(timezone=True)),
        sa.CheckConstraint(
            "status IN ('available', 'in_use', 'maintenance')", name="car_status_is_known"
        ),
        sa.CheckConstraint(
            "status = 'maintenance' OR maintenance_until IS NULL",
            name="maintenance_date_only_in_maintenance",
        ),
    )
    op.create_table(
        "rentals",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("car_id", sa.Integer, sa.ForeignKey("cars.id"), nullable=False, index=True),
        sa.Column("customer_name", sa.String(100), nullable=False),
        sa.Column("start_date", sa.Date, nullable=False),
        sa.Column("end_date", sa.Date, nullable=False),
        sa.Column("picked_up_at", sa.DateTime(timezone=True)),
        sa.Column("returned_at", sa.DateTime(timezone=True)),
        sa.Column("cancelled_at", sa.DateTime(timezone=True)),
        sa.CheckConstraint("end_date > start_date", name="rental_ends_after_start"),
        sa.CheckConstraint(
            "returned_at IS NULL OR picked_up_at IS NOT NULL", name="return_requires_pickup"
        ),
        sa.CheckConstraint(
            "cancelled_at IS NULL OR picked_up_at IS NULL", name="cancelled_was_never_picked_up"
        ),
    )
    op.create_table(
        "employees",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("name", sa.String(100), nullable=False),
        sa.Column("role", sa.String(20), nullable=False),
        sa.Column("api_key_hash", sa.String(64), nullable=False, unique=True),
        sa.CheckConstraint(
            "role IN ('viewer', 'operator', 'admin')", name="employee_role_is_known"
        ),
    )

    # Two open rentals of one car never share a date. btree_gist lets a GiST index compare car_id.
    op.execute("CREATE EXTENSION IF NOT EXISTS btree_gist")
    op.execute("""
        ALTER TABLE rentals ADD CONSTRAINT no_overlapping_rentals
        EXCLUDE USING gist (car_id WITH =, daterange(start_date, end_date, '[)') WITH &&)
        WHERE (returned_at IS NULL AND cancelled_at IS NULL)
    """)

    # A car is with one customer at a time. An overdue rental is past its dates but still out, so
    # the constraint above does not notice it.
    op.execute("""
        CREATE UNIQUE INDEX one_active_rental ON rentals (car_id)
        WHERE picked_up_at IS NOT NULL AND returned_at IS NULL
    """)

    # Deleting a car is final.
    op.execute("""
        CREATE FUNCTION forbid_deleted_car_update() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
            RAISE EXCEPTION 'car % is deleted and cannot be changed', OLD.id
                USING ERRCODE = 'restrict_violation';
        END $$
    """)
    op.execute("""
        CREATE TRIGGER deleted_car_is_final BEFORE UPDATE ON cars
        FOR EACH ROW WHEN (OLD.deleted_at IS NOT NULL)
        EXECUTE FUNCTION forbid_deleted_car_update()
    """)


def downgrade() -> None:
    op.drop_table("rentals")
    op.drop_table("employees")
    op.drop_table("cars")
    op.execute("DROP FUNCTION forbid_deleted_car_update()")
