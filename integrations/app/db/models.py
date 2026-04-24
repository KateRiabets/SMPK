from datetime import datetime
from sqlalchemy import Column, Integer, String, Boolean, DateTime, Text, JSON, ForeignKey
from sqlalchemy.orm import relationship
from app.db.database import Base


class GoogleAccount(Base):
    __tablename__ = "google_accounts"

    id             = Column(Integer, primary_key=True)
    user_id        = Column(Integer, nullable=False, unique=True, index=True)
    google_email   = Column(String(255), nullable=False)
    access_token   = Column(Text, nullable=False)
    refresh_token  = Column(Text, nullable=False)
    token_expiry   = Column(DateTime, nullable=False)
    app_calendar_id = Column(String(255), nullable=True)
    created_at     = Column(DateTime, default=datetime.utcnow)
    updated_at     = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    calendars      = relationship("Calendar",     back_populates="account", cascade="all, delete-orphan")
    watch_channels = relationship("WatchChannel", back_populates="account", cascade="all, delete-orphan")


class Calendar(Base):
    __tablename__ = "calendars"

    id                   = Column(Integer, primary_key=True)
    account_id           = Column(Integer, ForeignKey("google_accounts.id"), nullable=False)
    google_calendar_id   = Column(String(255), nullable=False)
    summary              = Column(String(255), nullable=True)
    selected_for_freebusy = Column(Boolean, default=True)
    is_primary           = Column(Boolean, default=False)

    account = relationship("GoogleAccount", back_populates="calendars")


class ExternalEventLink(Base):
    __tablename__ = "external_event_links"

    id                 = Column(Integer, primary_key=True)
    internal_type      = Column(String(50), nullable=False)   # "event" | "consultation"
    internal_id        = Column(Integer, nullable=False)
    user_id            = Column(Integer, nullable=False, index=True)
    google_calendar_id = Column(String(255), nullable=False)
    external_id        = Column(String(255), nullable=False)  # Google Event ID
    external_url       = Column(Text, nullable=True)
    created_at         = Column(DateTime, default=datetime.utcnow)
    updated_at         = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)


class KpiScheduleCache(Base):
    __tablename__ = "kpi_schedule_cache"

    id            = Column(Integer, primary_key=True)
    resource_type = Column(String(20), nullable=False)   # "group" | "teacher"
    resource_id   = Column(String(100), nullable=False)
    week_start    = Column(DateTime, nullable=False)
    data          = Column(JSON, nullable=False)
    fetched_at    = Column(DateTime, default=datetime.utcnow)


class WatchChannel(Base):
    __tablename__ = "watch_channels"

    id                 = Column(Integer, primary_key=True)
    account_id         = Column(Integer, ForeignKey("google_accounts.id"), nullable=False)
    google_calendar_id = Column(String(255), nullable=False)
    channel_id         = Column(String(255), nullable=False, unique=True)
    resource_id        = Column(String(255), nullable=True)
    expiration         = Column(DateTime, nullable=False)
    is_active          = Column(Boolean, default=True)

    account = relationship("GoogleAccount", back_populates="watch_channels")
