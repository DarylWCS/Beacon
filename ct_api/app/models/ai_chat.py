"""Conversation state for the Beacon assistant.

Durable in `ct_config` rather than Redis: the transcript has to survive a reload, be
auditable, and be replayable into the next turn. Redis is for rate limits and cancel
flags, neither of which needs to outlive the process.

`ChatMessage.content` holds the provider's content *blocks* verbatim -- text, thinking,
tool_use and tool_result -- not a rendered string. Replaying a turn means handing those
blocks back unchanged; storing only the text would silently drop the tool history and
break multi-turn reasoning.
"""
from datetime import datetime

from sqlalchemy import (
    String, Integer, BigInteger, JSON, DateTime, ForeignKey,
    UniqueConstraint, Index, func,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base, TimestampMixin, gen_uuid


class ChatSession(Base, TimestampMixin):
    __tablename__ = "atlas_chat_sessions"
    __table_args__ = (
        Index("atlas_chat_sessions_owner_idx", "owner", "board_id"),
    )

    id: Mapped[str] = mapped_column(String(50), primary_key=True, default=gen_uuid)
    owner: Mapped[str] = mapped_column(String(120), nullable=False, default="maya")
    # Plain column, no FK: deleting a board should not delete the record of what was
    # asked about it.
    board_id: Mapped[str | None] = mapped_column(String(50))
    title: Mapped[str | None] = mapped_column(String(200))
    last_activity_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )

    messages: Mapped[list["ChatMessage"]] = relationship(
        back_populates="session",
        cascade="all, delete-orphan",
        order_by="ChatMessage.seq",
    )


class ChatMessage(Base):
    __tablename__ = "atlas_chat_messages"
    __table_args__ = (
        # Append-only under concurrency: a second writer at the same seq fails loudly
        # instead of interleaving two turns into one transcript.
        UniqueConstraint("session_id", "seq", name="atlas_chat_messages_seq_key"),
        Index("atlas_chat_messages_session_idx", "session_id", "seq"),
    )

    # BigInteger on Postgres, but SQLite only autoincrements INTEGER PRIMARY KEY,
    # and the test database is SQLite (tests/conftest.py).
    id: Mapped[int] = mapped_column(
        BigInteger().with_variant(Integer, "sqlite"),
        primary_key=True, autoincrement=True,
    )
    session_id: Mapped[str] = mapped_column(
        ForeignKey("atlas_chat_sessions.id", ondelete="CASCADE"), nullable=False
    )
    seq: Mapped[int] = mapped_column(Integer, nullable=False)
    role: Mapped[str] = mapped_column(String(20), nullable=False)   # user | assistant
    content: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    usage: Mapped[dict | None] = mapped_column(JSON)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )

    session: Mapped["ChatSession"] = relationship(back_populates="messages")
