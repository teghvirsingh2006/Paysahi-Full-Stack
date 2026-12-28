from sqlalchemy import (
    Column, Integer, Text, ForeignKey,
    DateTime, JSON, UniqueConstraint
)
from sqlalchemy.orm import relationship
from sqlalchemy.sql import func

from app.database.connection import Base


class RegulatoryChunk(Base):
    __tablename__ = "regulatory_chunks"

    __table_args__ = (
        UniqueConstraint(
            "document_id",
            "page_number",
            "chunk_index",
            name="uq_document_page_chunk"
        ),
    )

    id = Column(Integer, primary_key=True, index=True)

    document_id = Column(
        Integer,
        ForeignKey("regulatory_documents.id", ondelete="CASCADE"),
        nullable=False,
        index=True
    )

    page_number = Column(Integer, nullable=False)

    chunk_index = Column(Integer, nullable=False)

    text = Column(Text, nullable=False)

    chunk_metadata = Column(JSON, nullable=True)

    created_at = Column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False
    )

    document = relationship("RegulatoryDocument", back_populates="chunks")
