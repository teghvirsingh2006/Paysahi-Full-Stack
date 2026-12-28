
from sqlalchemy import (
    Column,
    Integer,
    BigInteger,
    String,
    ForeignKey,
    DateTime,
    CheckConstraint,
    UniqueConstraint
)
from sqlalchemy.orm import relationship
from sqlalchemy.sql import func

from app.database.connection import Base


class Transaction(Base):
    __tablename__ = "transactions"

    __table_args__ = (
        CheckConstraint(
            "amount_paise > 0",
            name="check_transaction_amount_positive"
        ),
        CheckConstraint(
            "kind IN ('P2P', 'P2M')",
            name="check_transaction_kind"
        ),
        CheckConstraint(
            "status IN ('INITIATED', 'PROCESSING', 'SUCCESS', "
            "'FAILED', 'PENDING', 'CREDITED', 'REVERSED')",
            name="check_transaction_status"
        ),
        UniqueConstraint(
            "user_id",
            "idempotency_key",
            name="uq_transaction_user_idempotency"
        ),
    )

    id = Column(
        Integer,
        primary_key=True,
        index=True
    )

    user_id = Column(
        Integer,
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True
    )

    bank_account_id = Column(
        Integer,
        ForeignKey("bank_accounts.id", ondelete="RESTRICT"),
        nullable=False
    )

    transaction_ref = Column(
        String(50),
        unique=True,
        nullable=False,
        index=True
    )

    kind = Column(
        String(10),
        nullable=False
    )

    amount_paise = Column(
        BigInteger,
        nullable=False
    )

    payee_name = Column(
        String(100),
        nullable=False
    )

    payee_vpa = Column(
        String(100),
        nullable=False
    )

    status = Column(
        String(20),
        nullable=False,
        default="INITIATED",
        server_default="INITIATED"
    )

    idempotency_key = Column(
        String(100),
        nullable=False
    )

    bank_reference = Column(
        String(100),
        nullable=True
    )

    failure_code = Column(
        String(50),
        nullable=True
    )

    failure_reason = Column(
        String(255),
        nullable=True
    )

    txn_at = Column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False
    )

    created_at = Column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False
    )

    updated_at = Column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False
    )

    user = relationship(
        "User",
        backref="transactions"
    )

    bank_account = relationship(
        "BankAccount",
        backref="transactions"
    )
