from sqlalchemy import (
    Column, Integer, BigInteger, String,
    ForeignKey, DateTime, CheckConstraint
)
from sqlalchemy.orm import relationship
from sqlalchemy.sql import func

from app.database.connection import Base


class Case(Base):
    __tablename__ = "cases"

    __table_args__ = (
        CheckConstraint(
            "compensation_paise >= 0",
            name="check_case_compensation_nonnegative"
        ),
        CheckConstraint(
            "retry_count >= 0 AND retry_count <= 3",
            name="check_case_retry_count_range"
        ),
        CheckConstraint(
            "recovery_status IN ('OPEN', 'RETRYING', 'RECOVERED', 'EXHAUSTED')",
            name="check_case_recovery_status"
        ),
    )

    id = Column(Integer, primary_key=True, index=True)

    transaction_id = Column(
        Integer,
        ForeignKey("transactions.id", ondelete="CASCADE"),
        unique=True,
        nullable=False,
        index=True
    )

    due_date = Column(DateTime(timezone=True), nullable=False)

    reversed_on = Column(DateTime(timezone=True), nullable=True)

    recovery_status = Column(
        String(20),
        nullable=False,
        default="OPEN",
        server_default="OPEN"
    )

    retry_count = Column(
        Integer,
        nullable=False,
        default=0,
        server_default="0"
    )

    last_retry_at = Column(DateTime(timezone=True), nullable=True)

    escalation_status = Column(
        String(30),
        nullable=False,
        default="NOT_ESCALATED",
        server_default="NOT_ESCALATED"
    )

    compensation_paise = Column(
        BigInteger,
        nullable=False,
        default=0,
        server_default="0"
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

    transaction = relationship("Transaction", backref="recovery_case")

    events = relationship(
        "CaseEvent",
        back_populates="case",
        cascade="all, delete-orphan"
    )