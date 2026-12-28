from sqlalchemy import Column, Integer, String, Date, DateTime
from sqlalchemy.orm import relationship
from sqlalchemy.sql import func

from app.database.connection import Base


class RegulatoryDocument(Base):
    __tablename__ = "regulatory_documents"

    id = Column(Integer, primary_key=True, index=True)

    title = Column(String(300), nullable=False)

    authority = Column(String(100), nullable=False)

    document_type = Column(String(100), nullable=True)

    version = Column(String(50), nullable=True)

    effective_date = Column(Date, nullable=True)

    source_url = Column(String(1000), nullable=True)

    file_hash = Column(String(128), unique=True, nullable=True)

    ingestion_status = Column(
        String(30),
        nullable=False,
        default="PENDING",
        server_default="PENDING"
    )

    created_at = Column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False
    )

    chunks = relationship(
        "RegulatoryChunk",
        back_populates="document",
        cascade="all, delete-orphan"
    )
