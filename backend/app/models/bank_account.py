from sqlalchemy import (
    Column, Integer, BigInteger, String, Boolean,
    ForeignKey, DateTime, UniqueConstraint
)
from sqlalchemy.orm import relationship
from sqlalchemy.sql import func

from app.database.connection import Base


class BankAccount(Base):
    __tablename__ = "bank_accounts"

    __table_args__ = (
        UniqueConstraint(
            "bank_name",
            "account_number",
            name="uq_bank_account_number"
        ),
    )

    id = Column(Integer, primary_key=True, index=True)

    user_id = Column(
        Integer,
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True
    )

    bank_name = Column(String(100), nullable=False)

    account_number = Column(String(20), nullable=False)

    account_holder_name = Column(String(100), nullable=False)

    balance_paise = Column(
        BigInteger,
        nullable=False,
        default=0,
        server_default="0"
    )

    is_active = Column(Boolean, default=True, nullable=False)

    created_at = Column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False
    )

    user = relationship("User", backref="bank_accounts")