from sqlalchemy import Column, Integer, String, ForeignKey, DateTime, JSON
from sqlalchemy.orm import relationship
from sqlalchemy.sql import func

from app.database.connection import Base


class OutboxEvent(Base):
    __tablename__ = "outbox_events"

    id = Column(Integer, primary_key=True, index=True)

    transaction_id = Column(
        Integer,
        ForeignKey("transactions.id", ondelete="SET NULL"),
        nullable=True,
        index=True
    )

    event_type = Column(String(50), nullable=False)

    payload = Column(JSON, nullable=False)

    attempts = Column(Integer, nullable=False, default=0, server_default="0")

    next_attempt_at = Column(
        DateTime(timezone=True),
        nullable=True
    )

    status = Column(
        String(30),
        nullable=False,
        default="PENDING",
        server_default="PENDING"
    )

    last_error = Column(String(500), nullable=True)

    created_at = Column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False
    )

    transaction = relationship("Transaction", backref="outbox_events")
