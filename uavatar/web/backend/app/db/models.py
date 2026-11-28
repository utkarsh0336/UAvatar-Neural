"""The 11 tables of docs_web/Database_Design_UI.md. UUID keys, TIMESTAMPTZ, explicit constraints and indexes.
Only the web backend touches these tables. No transcript text ever goes into audit/session events."""
import uuid
from datetime import datetime

from sqlalchemy import (BigInteger, Boolean, CheckConstraint, DateTime, ForeignKey, Index, Integer, String, Text,
                        UniqueConstraint, func, text)
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    pass


def _id() -> Mapped[uuid.UUID]:
    return mapped_column(UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()"))


def _ts(nullable: bool = False, default: bool = True) -> Mapped[datetime]:
    return mapped_column(DateTime(timezone=True), nullable=nullable, server_default=func.now() if default else None)


def _user_fk(ondelete: str = "CASCADE", nullable: bool = False) -> Mapped[uuid.UUID]:
    return mapped_column(UUID(as_uuid=True), ForeignKey("users.id", ondelete=ondelete), nullable=nullable)


class User(Base):
    __tablename__ = "users"
    id: Mapped[uuid.UUID] = _id()
    email: Mapped[str] = mapped_column(Text, unique=True)           # stored normalized (lower-case, trimmed)
    display_name: Mapped[str] = mapped_column(String(80))
    status: Mapped[str] = mapped_column(String(16), server_default="active")
    email_verified_at: Mapped[datetime | None] = _ts(nullable=True, default=False)
    created_at: Mapped[datetime] = _ts()
    updated_at: Mapped[datetime] = _ts()
    __table_args__ = (CheckConstraint("status in ('active','disabled')", name="ck_users_status"),
                      CheckConstraint("email = lower(btrim(email)) and length(email) between 3 and 254", name="ck_users_email_normalized"))


class AuthIdentity(Base):
    __tablename__ = "auth_identities"
    id: Mapped[uuid.UUID] = _id()
    user_id: Mapped[uuid.UUID] = _user_fk()
    provider: Mapped[str] = mapped_column(String(16))
    provider_subject: Mapped[str] = mapped_column(Text)
    password_hash: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = _ts()
    __table_args__ = (UniqueConstraint("provider", "provider_subject", name="uq_identity_provider_subject"),
                      CheckConstraint("provider in ('password','google','microsoft')", name="ck_identity_provider"),
                      CheckConstraint("(provider = 'password') = (password_hash is not null)", name="ck_identity_password_only"),
                      Index("ix_identity_user", "user_id"))


class AuthSession(Base):
    __tablename__ = "auth_sessions"
    id: Mapped[uuid.UUID] = _id()
    user_id: Mapped[uuid.UUID] = _user_fk()
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    created_at: Mapped[datetime] = _ts()
    expires_at: Mapped[datetime] = _ts(default=False)
    revoked_at: Mapped[datetime | None] = _ts(nullable=True, default=False)
    __table_args__ = (Index("ix_auth_sessions_user_expires", "user_id", "expires_at"),)


class EmailToken(Base):
    __tablename__ = "email_tokens"
    id: Mapped[uuid.UUID] = _id()
    user_id: Mapped[uuid.UUID] = _user_fk()
    purpose: Mapped[str] = mapped_column(String(24))
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    created_at: Mapped[datetime] = _ts()
    expires_at: Mapped[datetime] = _ts(default=False)
    used_at: Mapped[datetime | None] = _ts(nullable=True, default=False)
    __table_args__ = (CheckConstraint("purpose in ('verify_email','reset_password')", name="ck_email_token_purpose"),
                      Index("ix_email_tokens_user_purpose_expires", "user_id", "purpose", "expires_at"))


class UserPreferences(Base):
    __tablename__ = "user_preferences"
    user_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    language: Mapped[str] = mapped_column(String(8), server_default="en")
    captions_enabled: Mapped[bool] = mapped_column(Boolean, server_default=text("true"))
    reduced_motion: Mapped[bool] = mapped_column(Boolean, server_default=text("false"))
    voice: Mapped[str] = mapped_column(String(16), server_default="jade")      # UAV-036: anika | jade
    updated_at: Mapped[datetime] = _ts()
    __table_args__ = (CheckConstraint("language in ('en','hi')", name="ck_prefs_language"),
                      CheckConstraint("voice in ('anika','jade')", name="ck_prefs_voice"))


class Conversation(Base):
    __tablename__ = "conversations"
    id: Mapped[uuid.UUID] = _id()
    user_id: Mapped[uuid.UUID] = _user_fk()
    title: Mapped[str] = mapped_column(String(120))
    version: Mapped[int] = mapped_column(BigInteger, server_default="1")
    saved_at: Mapped[datetime] = _ts()
    updated_at: Mapped[datetime] = _ts()
    __table_args__ = (CheckConstraint("version > 0", name="ck_conversation_version_positive"),
                      CheckConstraint("length(btrim(title)) > 0", name="ck_conversation_title"),
                      Index("ix_conversations_user_updated", "user_id", text("updated_at DESC")))


class Message(Base):
    __tablename__ = "messages"
    id: Mapped[uuid.UUID] = _id()
    conversation_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("conversations.id", ondelete="CASCADE"))
    sequence_number: Mapped[int] = mapped_column(Integer)
    role: Mapped[str] = mapped_column(String(16))
    content: Mapped[str] = mapped_column(Text)
    language: Mapped[str] = mapped_column(String(8), server_default="en")
    created_at: Mapped[datetime] = _ts()
    __table_args__ = (UniqueConstraint("conversation_id", "sequence_number", name="uq_message_sequence"),
                      CheckConstraint("role in ('user','assistant')", name="ck_message_role"),
                      CheckConstraint("length(content) > 0", name="ck_message_content"),
                      CheckConstraint("sequence_number >= 0", name="ck_message_sequence"))


class AvatarSession(Base):
    __tablename__ = "avatar_sessions"
    id: Mapped[uuid.UUID] = _id()
    user_id: Mapped[uuid.UUID] = _user_fk()
    avatar_id: Mapped[str] = mapped_column(String(32), server_default="nancy")
    mode: Mapped[str] = mapped_column(String(8))
    status: Mapped[str] = mapped_column(String(12), server_default="starting")
    started_at: Mapped[datetime] = _ts()
    ended_at: Mapped[datetime | None] = _ts(nullable=True, default=False)
    __table_args__ = (CheckConstraint("mode in ('voice','video')", name="ck_avatar_session_mode"),
                      CheckConstraint("status in ('starting','ready','active','ending','ended','failed')", name="ck_avatar_session_status"),
                      Index("ix_avatar_sessions_user_status", "user_id", "status"))


class ConversationResume(Base):
    __tablename__ = "conversation_resumes"
    id: Mapped[uuid.UUID] = _id()
    conversation_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("conversations.id", ondelete="CASCADE"))
    avatar_session_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("avatar_sessions.id", ondelete="CASCADE"))
    resumed_at: Mapped[datetime] = _ts()
    __table_args__ = (Index("ix_resumes_conversation_resumed", "conversation_id", text("resumed_at DESC")),)


class SessionEvent(Base):
    __tablename__ = "session_events"
    id: Mapped[uuid.UUID] = _id()
    avatar_session_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("avatar_sessions.id", ondelete="CASCADE"))
    event_type: Mapped[str] = mapped_column(String(40))
    created_at: Mapped[datetime] = _ts()
    __table_args__ = (Index("ix_session_events_session_created", "avatar_session_id", text("created_at DESC")),)


class AuditLog(Base):
    __tablename__ = "audit_logs"
    id: Mapped[uuid.UUID] = _id()
    user_id: Mapped[uuid.UUID | None] = _user_fk(ondelete="SET NULL", nullable=True)
    event_type: Mapped[str] = mapped_column(String(40))
    created_at: Mapped[datetime] = _ts()
    __table_args__ = (Index("ix_audit_logs_user_created", "user_id", text("created_at DESC")),)
