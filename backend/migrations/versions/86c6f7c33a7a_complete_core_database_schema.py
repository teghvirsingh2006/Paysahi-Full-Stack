
"""complete core database schema

Revision ID: 86c6f7c33a7a
Revises: a1c2e53abc6b
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# Revision identifiers
revision: str = "86c6f7c33a7a"
down_revision: Union[str, Sequence[str], None] = "a1c2e53abc6b"
branch_labels = None
depends_on = None


def upgrade() -> None:

    # 1. Regulatory documents
    op.create_table(
        "regulatory_documents",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("title", sa.String(300), nullable=False),
        sa.Column("authority", sa.String(100), nullable=False),
        sa.Column("document_type", sa.String(100)),
        sa.Column("version", sa.String(50)),
        sa.Column("effective_date", sa.Date()),
        sa.Column("source_url", sa.String(1000)),
        sa.Column("file_hash", sa.String(128), unique=True),
        sa.Column(
            "ingestion_status",
            sa.String(30),
            nullable=False,
            server_default="PENDING",
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
    )

    op.create_index(
        "ix_regulatory_documents_id",
        "regulatory_documents",
        ["id"],
    )

    # 2. Regulatory chunks
    op.create_table(
        "regulatory_chunks",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "document_id",
            sa.Integer(),
            sa.ForeignKey(
                "regulatory_documents.id",
                ondelete="CASCADE",
            ),
            nullable=False,
        ),
        sa.Column("page_number", sa.Integer(), nullable=False),
        sa.Column("chunk_index", sa.Integer(), nullable=False),
        sa.Column("text", sa.Text(), nullable=False),
        sa.Column("chunk_metadata", sa.JSON()),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.UniqueConstraint(
            "document_id",
            "page_number",
            "chunk_index",
            name="uq_document_page_chunk",
        ),
    )

    op.create_index(
        "ix_regulatory_chunks_id",
        "regulatory_chunks",
        ["id"],
    )

    op.create_index(
        "ix_regulatory_chunks_document_id",
        "regulatory_chunks",
        ["document_id"],
    )

    # 3. Cases
    op.create_table(
        "cases",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "transaction_id",
            sa.Integer(),
            sa.ForeignKey("transactions.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("due_date", sa.DateTime(timezone=True), nullable=False),
        sa.Column("reversed_on", sa.DateTime(timezone=True)),
        sa.Column(
            "escalation_status",
            sa.String(30),
            nullable=False,
            server_default="NOT_ESCALATED",
        ),
        sa.Column(
            "compensation_paise",
            sa.BigInteger(),
            nullable=False,
            server_default="0",
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.CheckConstraint(
            "compensation_paise >= 0",
            name="check_case_compensation_nonnegative",
        ),
        sa.UniqueConstraint(
            "transaction_id",
            name="uq_cases_transaction_id",
        ),
    )

    op.create_index(
        "ix_cases_id",
        "cases",
        ["id"],
    )

    # 4. Outbox events
    op.create_table(
        "outbox_events",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "transaction_id",
            sa.Integer(),
            sa.ForeignKey("transactions.id", ondelete="SET NULL"),
        ),
        sa.Column("event_type", sa.String(50), nullable=False),
        sa.Column("payload", sa.JSON(), nullable=False),
        sa.Column("attempts", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("next_attempt_at", sa.DateTime(timezone=True)),
        sa.Column("status", sa.String(30), nullable=False, server_default="PENDING"),
        sa.Column("last_error", sa.String(500)),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
    )

    op.create_index(
        "ix_outbox_events_id",
        "outbox_events",
        ["id"],
    )

    # 5. Webhook events
    op.create_table(
        "webhook_events",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("event_id", sa.String(100), nullable=False, unique=True),
        sa.Column(
            "transaction_id",
            sa.Integer(),
            sa.ForeignKey("transactions.id", ondelete="SET NULL"),
        ),
        sa.Column("payload", sa.JSON(), nullable=False),
        sa.Column("signature_valid", sa.Boolean(), nullable=False),
        sa.Column(
            "processing_status",
            sa.String(30),
            nullable=False,
            server_default="RECEIVED",
        ),
        sa.Column("error_message", sa.String(500)),
        sa.Column(
            "received_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.Column("processed_at", sa.DateTime(timezone=True)),
    )

    op.create_index(
        "ix_webhook_events_id",
        "webhook_events",
        ["id"],
    )

    # 6. Case events
    op.create_table(
        "case_events",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "case_id",
            sa.Integer(),
            sa.ForeignKey("cases.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("event_type", sa.String(50), nullable=False),
        sa.Column("description", sa.String(500)),
        sa.Column("event_metadata", sa.JSON()),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
    )

    op.create_index(
        "ix_case_events_id",
        "case_events",
        ["id"],
    )

    op.create_index(
        "ix_case_events_case_id",
        "case_events",
        ["case_id"],
    )

    # 7. Bank account changes
    op.add_column(
        "bank_accounts",
        sa.Column(
            "balance_paise",
            sa.BigInteger(),
            nullable=False,
            server_default="0",
        ),
    )

    op.drop_constraint(
        "bank_accounts_account_number_key",
        "bank_accounts",
        type_="unique",
    )

    op.create_index(
        "ix_bank_accounts_user_id",
        "bank_accounts",
        ["user_id"],
    )

    op.create_unique_constraint(
        "uq_bank_account_number",
        "bank_accounts",
        ["bank_name", "account_number"],
    )

    op.drop_column("bank_accounts", "balance")

    # 8. Transaction changes

    # Existing transactions table is empty, so these required columns
    # do not need placeholder server defaults.
    op.add_column(
        "transactions",
        sa.Column("kind", sa.String(10), nullable=False),
    )

    op.add_column(
        "transactions",
        sa.Column("amount_paise", sa.BigInteger(), nullable=False),
    )

    op.add_column(
        "transactions",
        sa.Column("idempotency_key", sa.String(100), nullable=False),
    )

    op.add_column(
        "transactions",
        sa.Column("bank_reference", sa.String(100)),
    )

    op.add_column(
        "transactions",
        sa.Column(
            "txn_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
    )

    op.alter_column(
        "transactions",
        "status",
        existing_type=sa.String(length=20),
        existing_nullable=False,
        server_default="INITIATED",
    )

    op.create_index(
        "ix_transactions_user_id",
        "transactions",
        ["user_id"],
    )

    op.create_unique_constraint(
        "uq_transaction_user_idempotency",
        "transactions",
        ["user_id", "idempotency_key"],
    )

    # Remove old columns. Their associated old check constraints
    # on transaction_type and amount are removed with those columns.
    op.drop_column("transactions", "transaction_type")
    op.drop_column("transactions", "initiated_at")
    op.drop_column("transactions", "amount")
    op.drop_column("transactions", "completed_at")

    # 9. User role
    op.add_column(
        "users",
        sa.Column(
            "role",
            sa.String(20),
            nullable=False,
            server_default="CUSTOMER",
        ),
    )

    op.create_check_constraint(
        "check_user_role",
        "users",
        "role IN ('CUSTOMER', 'OPS')",
    )

    # 10. Transaction constraints

    # Remove the original lowercase status constraint before
    # creating the new uppercase status constraint.
    op.drop_constraint(
        "check_transaction_status",
        "transactions",
        type_="check",
    )

    op.create_check_constraint(
        "check_transaction_amount_positive",
        "transactions",
        "amount_paise > 0",
    )

    op.create_check_constraint(
        "check_transaction_kind",
        "transactions",
        "kind IN ('P2P', 'P2M')",
    )

    op.create_check_constraint(
        "check_transaction_status",
        "transactions",
        "status IN ('INITIATED', 'PROCESSING', 'SUCCESS', "
        "'FAILED', 'PENDING', 'CREDITED', 'REVERSED')",
    )


def downgrade() -> None:

    # 1. Remove new transaction constraints
    op.drop_constraint(
        "check_transaction_status",
        "transactions",
        type_="check",
    )

    op.drop_constraint(
        "check_transaction_kind",
        "transactions",
        type_="check",
    )

    op.drop_constraint(
        "check_transaction_amount_positive",
        "transactions",
        type_="check",
    )

    # 2. Restore old transaction columns
    op.add_column(
        "transactions",
        sa.Column(
            "completed_at",
            sa.DateTime(timezone=True),
            nullable=True,
        ),
    )

    op.add_column(
        "transactions",
        sa.Column(
            "amount",
            sa.Numeric(12, 2),
            nullable=False,
            server_default="0",
        ),
    )

    op.add_column(
        "transactions",
        sa.Column(
            "initiated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
    )

    op.add_column(
        "transactions",
        sa.Column(
            "transaction_type",
            sa.String(10),
            nullable=False,
            server_default="P2P",
        ),
    )

    # Restore values where possible before removing the new columns.
    op.execute(
        """
        UPDATE transactions
        SET
            amount = amount_paise / 100.0,
            transaction_type = kind,
            initiated_at = txn_at,
            status = CASE
                WHEN status = 'INITIATED' THEN 'initiated'
                WHEN status = 'PROCESSING' THEN 'pending'
                WHEN status = 'PENDING' THEN 'pending'
                WHEN status = 'SUCCESS' THEN 'success'
                WHEN status = 'CREDITED' THEN 'success'
                WHEN status = 'FAILED' THEN 'failed'
                WHEN status = 'REVERSED' THEN 'reversed'
                ELSE 'pending'
            END
        """
    )

    op.drop_constraint(
        "uq_transaction_user_idempotency",
        "transactions",
        type_="unique",
    )

    op.drop_index(
        "ix_transactions_user_id",
        table_name="transactions",
    )

    op.drop_column("transactions", "txn_at")
    op.drop_column("transactions", "bank_reference")
    op.drop_column("transactions", "idempotency_key")
    op.drop_column("transactions", "amount_paise")
    op.drop_column("transactions", "kind")

    op.alter_column(
        "transactions",
        "status",
        existing_type=sa.String(length=20),
        existing_nullable=False,
        server_default=None,
    )

    # 3. Restore original transaction constraints
    op.create_check_constraint(
        "check_transaction_status",
        "transactions",
        "status IN ('initiated', 'pending', 'success', 'failed', 'reversed')",
    )

    op.create_check_constraint(
        "check_transaction_type",
        "transactions",
        "transaction_type IN ('P2P', 'P2M')",
    )

    op.create_check_constraint(
        "check_transaction_amount_positive",
        "transactions",
        "amount > 0",
    )

    # 4. Remove user role
    op.drop_constraint(
        "check_user_role",
        "users",
        type_="check",
    )

    op.drop_column("users", "role")

    # 5. Restore bank account schema
    op.add_column(
        "bank_accounts",
        sa.Column(
            "balance",
            sa.Numeric(12, 2),
            nullable=False,
            server_default="0",
        ),
    )

    op.drop_constraint(
        "uq_bank_account_number",
        "bank_accounts",
        type_="unique",
    )

    op.drop_index(
        "ix_bank_accounts_user_id",
        table_name="bank_accounts",
    )

    op.create_unique_constraint(
        "bank_accounts_account_number_key",
        "bank_accounts",
        ["account_number"],
    )

    op.drop_column("bank_accounts", "balance_paise")

    # 6. Drop new tables in dependency order.
    # Dropping a table also removes its indexes and constraints.
    op.drop_table("case_events")
    op.drop_table("webhook_events")
    op.drop_table("outbox_events")
    op.drop_table("cases")
    op.drop_table("regulatory_chunks")
    op.drop_table("regulatory_documents")
