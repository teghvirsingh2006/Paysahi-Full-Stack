from sqlalchemy import Column, Integer, String, Boolean, ForeignKey, DateTime, JSON
from sqlalchemy.orm import relationship
from sqlalchemy.sql import func

from app.database.connection import Base


class WebhookEvent(Base):
    __tablename__ = "webhook_events"

    id = Column(Integer, primary_key=True, index=True)

    event_id = Column(String(100), unique=True, nullable=False, index=True)

    transaction_id = Column(
        Integer,
        ForeignKey("transactions.id", ondelete="SET NULL"),
        nullable=True,
        index=True
    )

    payload = Column(JSON, nullable=False)

    signature_valid = Column(Boolean, nullable=False)

    processing_status = Column(
        String(30),
        nullable=False,
        default="RECEIVED",
        server_default="RECEIVED"
    )

    error_message = Column(String(500), nullable=True)

    received_at = Column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False
    )

    processed_at = Column(DateTime(timezone=True), nullable=True)

    transaction = relationship("Transaction", backref="webhook_events")
