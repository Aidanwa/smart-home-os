# SQLAlchemy Tables
import uuid
from datetime import date, datetime
from sqlalchemy import (String, Boolean, BigInteger, Date, DateTime, Double, Numeric, ForeignKey, UniqueConstraint, Integer,
                        Index, SmallInteger, Text, text, true, false)
from sqlalchemy.dialects.postgresql import UUID, JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship
from sqlalchemy.sql import func
from .core import Base

class User(Base):
    __tablename__ = "users"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    username: Mapped[str] = mapped_column(String(50), unique=True, nullable=False)
    hashed_password: Mapped[str] = mapped_column(String(255), nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    # In every login cookie ("sv"); raising it signs out every cookie made before (password change,
    # "Sign out other devices", an admin resetting the password or disabling the account).
    session_version: Mapped[int] = mapped_column(Integer, default=0, server_default="0", nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    # "admin" (everything) or "member" (only `permissions` and the devices in user_device_access).
    role: Mapped[str] = mapped_column(String(16), default="member", server_default="member", nullable=False)
    # Member abilities, each a bool: routines, assistant, devices, home (gateway core/access.py).
    permissions: Mapped[dict] = mapped_column(JSONB, default=dict, server_default='{}', nullable=False)

    # User's integration secrets (e.g., Spotify, OpenAI)
    secrets: Mapped[list["UserSecret"]] = relationship(back_populates="user", cascade="all, delete-orphan")
    # User preferences
    preferences: Mapped["UserPreference"] = relationship(back_populates="user", cascade="all, delete-orphan", uselist=False)

class LogicalZone(Base):
    """Platform-Managed Logical Zones (Decoupled Room Concept)"""
    __tablename__ = "logical_zones"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    name: Mapped[str] = mapped_column(String(100), unique=False, nullable=False)
    zone_type: Mapped[str] = mapped_column(String(50), default="room")
    display_order: Mapped[int] = mapped_column(default=0)

    # --- New Spatial Layout Fields ---
    floor_level: Mapped[int] = mapped_column(default=1) # e.g., 0=Basement, 1=Main Floor, 2=Upstairs
    shape_type: Mapped[str] = mapped_column(String(50), default="rectangle") # Ready for 'l-shape', etc. later
    
    # Dimensions (Relative grid units or meters, allows the UI to draw the room proportionally)
    width: Mapped[float] = mapped_column(Numeric(6, 2), default=100.00)
    height: Mapped[float] = mapped_column(Numeric(6, 2), default=100.00)
    
    # Position of this room on the Macro Floor Plan Canvas
    pos_x: Mapped[float] = mapped_column(Numeric(6, 2), default=0.00)
    pos_y: Mapped[float] = mapped_column(Numeric(6, 2), default=0.00)

    # Color of room for frontend:
    color: Mapped[str | None] = mapped_column(String(20), default="#64748b")

    # Relationship to placements
    device_placements: Mapped[list["DevicePlacement"]] = relationship(back_populates="zone")


class DevicePlacement(Base):
    """Maps physical Zigbee MAC addresses to Logical Zones and Spatial X/Y/Z Coordinates"""
    __tablename__ = "device_placements"

    ieee_address: Mapped[str] = mapped_column(String(30), primary_key=True)
    zone_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("logical_zones.id", ondelete="SET NULL"))
    
    # Position of this device INSIDE the room (Micro Canvas). 
    # STRICT RULE: These should be percentages (0.00 to 100.00) relative to the room's width/height!
    pos_x: Mapped[float] = mapped_column(Numeric(6, 2), default=50.00) # Default to center of room
    pos_y: Mapped[float] = mapped_column(Numeric(6, 2), default=50.00) # Default to center of room
    pos_z: Mapped[float] = mapped_column(Numeric(6, 2), default=0.00)  # Reserved for elevation (ceiling light vs floor plug)

    # Relationship back to the zone
    zone: Mapped["LogicalZone"] = relationship(back_populates="device_placements")

class UserSecret(Base):
    """The Vault: Storing encrypted integration credentials"""
    __tablename__ = "user_secrets"
    __table_args__ = (UniqueConstraint('user_id', 'provider', name='unique_user_provider'),)

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    provider: Mapped[str] = mapped_column(String(50), nullable=False)
    encrypted_credentials: Mapped[str] = mapped_column(String, nullable=False)

    user: Mapped["User"] = relationship(back_populates="secrets")

class UserPreference(Base):
    """Unstructured UI Option Bags & Agent Personality Overrides"""
    __tablename__ = "user_preferences"

    # Using user_id as the primary key ensures a strict 1-to-1 relationship
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    
    # JSONB allows for ultra-fast, indexable document storage inside Postgres
    ui_settings: Mapped[dict] = mapped_column(JSONB, default=dict, server_default='{}')
    agent_settings: Mapped[dict] = mapped_column(JSONB, default=dict, server_default='{}')
    
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())

    # Link back to the User object
    user: Mapped["User"] = relationship(back_populates="preferences")

class PushSubscription(Base):
    """One browser/phone that receives web push notifications for a user (the installed app's
    PushManager subscription). The endpoint is the push service URL (Apple, Google, Mozilla)."""
    __tablename__ = "push_subscriptions"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    endpoint: Mapped[str] = mapped_column(Text, unique=True, nullable=False)
    p256dh: Mapped[str] = mapped_column(String(200), nullable=False)
    auth: Mapped[str] = mapped_column(String(100), nullable=False)
    label: Mapped[str | None] = mapped_column(String(100))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    last_ok_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class ApiToken(Base):
    """A long-lived personal API token (e.g. an iPhone Shortcut). It acts as its user with full
    access, sent as `Authorization: Bearer <token>`. Only the SHA-256 of the token is stored; it is
    shown once at creation. Revoking deletes the row."""
    __tablename__ = "api_tokens"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    prefix: Mapped[str] = mapped_column(String(16), nullable=False)  # first characters, to tell tokens apart
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    last_used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # None: full API access as above. "caldav": a calendar password, accepted only by /dav
    # (api/dav_routes.py) and refused everywhere else.
    scope: Mapped[str | None] = mapped_column(String(16))


class OAuthClient(Base):
    """A program that registered itself to ask for a Claude connection (OAuth dynamic client
    registration, services/gateway/connector/). Registering grants nothing: a person still has to sign in
    and approve on the hub's own page. Redirect addresses are limited to Claude's callback (and, on
    the tailnet only, this computer) when registering. Unused ones are deleted after a day."""
    __tablename__ = "oauth_clients"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    name: Mapped[str] = mapped_column(String(80), nullable=False)
    redirect_uris: Mapped[list] = mapped_column(JSONB, nullable=False)
    # SHA-256 of the client secret, for a client that asked for one; None = a public client (PKCE only).
    secret_hash: Mapped[str | None] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class McpConnection(Base):
    """One approved Claude connection (services/gateway/connector/): acts as its user through /mcp, with only
    the areas chosen when it was approved. Only SHA-256 hashes of its tokens are stored. Ends when
    revoked (row deleted), when the refresh token expires, when the account signs out other devices
    (session_version), or when the account is disabled."""
    __tablename__ = "mcp_connections"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    client_id: Mapped[str] = mapped_column(ForeignKey("oauth_clients.id", ondelete="CASCADE"), nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(80), nullable=False)  # what the approval page called it
    areas: Mapped[list] = mapped_column(JSONB, nullable=False)  # of connector.core.AREAS ("health", "calendar", "todo")
    session_version: Mapped[int] = mapped_column(Integer, nullable=False)  # the user's, when approved
    access_hash: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    access_expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    refresh_hash: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    # The refresh token it replaced: presented again, it means a copy is in someone else's hands,
    # so the connection is ended.
    prev_refresh_hash: Mapped[str | None] = mapped_column(String(64), index=True)
    refresh_expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    last_used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class CalendarProfile(Base):
    """Whether the calendar is on for this person (Settings → Account; off by default). The events
    themselves are in Radicale (docs/calendar.md), in a folder named after the user id."""
    __tablename__ = "calendar_profiles"

    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    enabled: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false(), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class TodoItem(Base):
    """One item on a person's to-do list (docs/todos.md). Private to its owner; ranked "frog first"
    by gateway todos/rank.py. frog_day marks the day it was (or is planned to be) that day's frog."""
    __tablename__ = "todo_items"
    __table_args__ = (Index("ix_todo_items_user_status", "user_id", "status"),)

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    notes: Mapped[str | None] = mapped_column(Text)
    importance: Mapped[str] = mapped_column(String(1), default="B", server_default="B", nullable=False)  # A-E
    effort: Mapped[str] = mapped_column(String(6), default="medium", server_default="medium", nullable=False)  # easy | medium | hard
    due_date: Mapped[date | None] = mapped_column(Date)
    status: Mapped[str] = mapped_column(String(8), default="open", server_default="open", nullable=False)  # open | done | dropped
    frog_day: Mapped[date | None] = mapped_column(Date)
    source: Mapped[str] = mapped_column(String(10), default="app", server_default="app", nullable=False)  # app | assistant | shortcut
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    done_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class Home(Base):
    """Global Home Configuration, Location & Weather Context (Singleton)"""
    __tablename__ = "home_profile"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    nickname: Mapped[str] = mapped_column(String(100), default="My Smart Home", nullable=False)
    
    # Location details
    address: Mapped[str | None] = mapped_column(String(255))
    timezone: Mapped[str] = mapped_column(String(50), default="UTC", nullable=False)

    # Floor boundary settings
    bottom_floor: Mapped[int] = mapped_column(Integer, default=1, server_default="1", nullable=False)
    top_floor: Mapped[int] = mapped_column(Integer, default=1, server_default="1", nullable=False)
    
    # Spatial coordinates (Numeric 9,6 is standard for storing lat/lng with high precision)
    latitude: Mapped[float | None] = mapped_column(Numeric(9, 6))
    longitude: Mapped[float | None] = mapped_column(Numeric(9, 6))
    
    # Flexible JSONB storage for weather API grid requirements 
    # (e.g., {"office": "OKX", "gridX": 33, "gridY": 35})
    weather_grid: Mapped[dict | None] = mapped_column(JSONB, server_default='{}')

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())

    residents: Mapped[list["HomeResident"]] = relationship(
        back_populates="home", cascade="all, delete-orphan", order_by="HomeResident.position", lazy="selectin")


class HomeResident(Base):
    """Someone who lives in the house (Settings → Home Profile). The count of residents is the
    number of rows. A resident may be linked to one account; deleting the account keeps the resident."""
    __tablename__ = "home_residents"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    home_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("home_profile.id", ondelete="CASCADE"), nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(50), default="", server_default="", nullable=False)
    user_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), unique=True)
    position: Mapped[int] = mapped_column(Integer, default=0, server_default="0", nullable=False)

    home: Mapped["Home"] = relationship(back_populates="residents")


class Routine(Base):
    """A household automation: triggers -> (conditions) -> ordered actions.
    triggers/conditions/actions are JSONB validated by services/gateway/scheduler/schema.py."""
    __tablename__ = "routines"
    __table_args__ = (UniqueConstraint("owner_user_id", "preset", name="uq_routines_owner_preset"),)

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    description: Mapped[str | None] = mapped_column(String(500))
    enabled: Mapped[bool] = mapped_column(Boolean, default=True, server_default=true(), nullable=False)
    # Whose credentials (Spotify, LLM) the routine's actions run with. Routines are visible to everyone.
    owner_user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    mode: Mapped[str] = mapped_column(String(16), default="single", server_default="single", nullable=False)
    grace_minutes: Mapped[int] = mapped_column(Integer, default=5, server_default="5", nullable=False)
    # One-time routines only: the scheduler deletes it once its last run succeeds (scheduler/engine.py).
    delete_when_done: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false(), nullable=False)
    # Made from a ready-made reminder (e.g. "health:tasks", services/gateway/health/reminders.py):
    # one per owner, and a health one is shown only to its owner (not even admins).
    preset: Mapped[str | None] = mapped_column(String(40))
    triggers: Mapped[list] = mapped_column(JSONB, default=list, server_default="[]", nullable=False)
    conditions: Mapped[list] = mapped_column(JSONB, default=list, server_default="[]", nullable=False)
    actions: Mapped[list] = mapped_column(JSONB, default=list, server_default="[]", nullable=False)
    schema_version: Mapped[int] = mapped_column(Integer, default=1, server_default="1", nullable=False)
    last_run_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_run_status: Mapped[str | None] = mapped_column(String(16))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())


class RoutineRun(Base):
    """One execution (or a recorded skip/miss) of a routine."""
    __tablename__ = "routine_runs"
    __table_args__ = (
        Index("ix_routine_runs_routine_started", "routine_id", "started_at"),
        # A scheduled occurrence can be recorded at most once, so catch-up can never double-fire.
        Index(
            "uq_routine_runs_occurrence", "routine_id", "trigger_id", "scheduled_for",
            unique=True, postgresql_where=text("scheduled_for IS NOT NULL"),
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    routine_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("routines.id", ondelete="CASCADE"), nullable=False)
    trigger_id: Mapped[str | None] = mapped_column(String(16))
    trigger_type: Mapped[str] = mapped_column(String(16), nullable=False)
    scheduled_for: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # running | success | partial | failed | skipped | missed | cancelled | interrupted
    status: Mapped[str] = mapped_column(String(16), nullable=False)
    late_seconds: Mapped[int | None] = mapped_column(Integer)
    trigger_detail: Mapped[dict] = mapped_column(JSONB, default=dict, server_default="{}", nullable=False)
    steps: Mapped[list] = mapped_column(JSONB, default=list, server_default="[]", nullable=False)
    error: Mapped[str | None] = mapped_column(Text)





class LightCurve(Base):
    """A day curve: warmth and/or brightness through the day, set by points at clock or sun times.
    points is JSONB validated by services/gateway/curves/schema.py. The lights following it are
    LightCurveMember rows; the gateway's curve controller keeps them on it (core of the feature)."""
    __tablename__ = "light_curves"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    enabled: Mapped[bool] = mapped_column(Boolean, default=True, server_default=true(), nullable=False)
    points: Mapped[list] = mapped_column(JSONB, default=list, server_default="[]", nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())


class LightCurveMember(Base):
    """A light (by IEEE) following a curve. The primary key makes it one curve per light."""
    __tablename__ = "light_curve_members"

    ieee_address: Mapped[str] = mapped_column(String(64), primary_key=True)
    curve_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("light_curves.id", ondelete="CASCADE"), nullable=False, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class UserDeviceAccess(Base):
    """Which devices a member can see or control. A member's level for a device is the highest of
    their grants that cover it: scope "all", "room:<zone id>" (devices placed in that room, and the
    room's occupancy), or "device:<ieee>". Not covered = hidden. Admins don't need rows."""
    __tablename__ = "user_device_access"

    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    scope: Mapped[str] = mapped_column(String(100), primary_key=True)
    level: Mapped[str] = mapped_column(String(8), nullable=False)  # "view" | "control"


# ---------------------------------------------------------------- history (gateway history/ package)
# Times are UTC. Values are device-native (°C, mired, kWh, brightness 0-254; `contact` true = closed).
# How long each table is kept: services/gateway/history/rollup.py.

class HistorySeries(Base):
    """One numeric property of one device. kind: gauge | counter (running kWh total) | setting
    (brightness, warmth) | hourly (linkquality) | daily (battery, battery voltage)."""
    __tablename__ = "history_series"
    __table_args__ = (UniqueConstraint("ieee", "property", name="uq_history_series_ieee_property"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    ieee: Mapped[str] = mapped_column(String(64), nullable=False)
    property: Mapped[str] = mapped_column(String(64), nullable=False)
    kind: Mapped[str] = mapped_column(String(16), nullable=False)
    unit: Mapped[str | None] = mapped_column(String(16))


class HistoryReading(Base):
    """A 5-minute bucket that had at least one new report. avg is weighted by time; covered_s is how
    much of the bucket is known. Settings only have `last`, and only when it changed."""
    __tablename__ = "history_readings"
    __table_args__ = (Index("ix_history_readings_bucket_brin", "bucket_start", postgresql_using="brin"),)

    series_id: Mapped[int] = mapped_column(ForeignKey("history_series.id"), primary_key=True)
    bucket_start: Mapped[datetime] = mapped_column(DateTime(timezone=True), primary_key=True)
    avg: Mapped[float | None] = mapped_column(Double)
    min: Mapped[float | None] = mapped_column(Double)
    max: Mapped[float | None] = mapped_column(Double)
    last: Mapped[float] = mapped_column(Double, nullable=False)
    covered_s: Mapped[int] = mapped_column(SmallInteger, server_default="0", nullable=False)


class HistoryHourly(Base):
    """Hourly summary of gauges and counters, plus the last linkquality. delta: energy used (kWh).
    flags: 1 = the meter went down (reset), 2 = use from before a gap is counted here (after_gap)."""
    __tablename__ = "history_hourly"

    series_id: Mapped[int] = mapped_column(ForeignKey("history_series.id"), primary_key=True)
    hour: Mapped[datetime] = mapped_column(DateTime(timezone=True), primary_key=True)
    avg: Mapped[float | None] = mapped_column(Double)
    min: Mapped[float | None] = mapped_column(Double)
    max: Mapped[float | None] = mapped_column(Double)
    last: Mapped[float] = mapped_column(Double, nullable=False)
    covered_s: Mapped[int] = mapped_column(SmallInteger, server_default="0", nullable=False)
    delta: Mapped[float | None] = mapped_column(Double)
    flags: Mapped[int] = mapped_column(SmallInteger, server_default="0", nullable=False)


class HistoryDailyValue(Base):
    """The last value of a slow reading (battery) on a home-timezone day."""
    __tablename__ = "history_daily_values"

    series_id: Mapped[int] = mapped_column(ForeignKey("history_series.id"), primary_key=True)
    day: Mapped[date] = mapped_column(Date, primary_key=True)
    last: Mapped[float] = mapped_column(Double, nullable=False)


class HistoryEvent(Base):
    """A change (or a button press). subject: an IEEE address, "room:<id>" or "presence:<user id>".
    origin: live | baseline (first seen, or changed while nothing was listening; `at` is when it was
    noticed). cause is a best guess by timing, not an audit log: app | assistant | shortcut (any API
    token) | routine | unknown. value/prev are JSON; no previous value is JSON null.
    person_id (home/away only) is who it's about, actor_id who did it. Never store usernames here."""
    __tablename__ = "history_events"
    __table_args__ = (
        Index("ix_history_events_subject_field_at", "subject", "field", "at"),
        Index("ix_history_events_at", "at"),
        Index("ix_history_events_person_id", "person_id"),
        Index("ix_history_events_actor_id", "actor_id"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    event_uuid: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), unique=True, nullable=False)
    at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    subject: Mapped[str] = mapped_column(String(64), nullable=False)
    person_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    field: Mapped[str] = mapped_column(String(64), nullable=False)
    value: Mapped[object] = mapped_column(JSONB, nullable=False)
    prev: Mapped[object] = mapped_column(JSONB, nullable=False)
    origin: Mapped[str] = mapped_column(String(16), nullable=False)
    cause: Mapped[str] = mapped_column(String(16), server_default="unknown", nullable=False)
    source: Mapped[str | None] = mapped_column(String(20))  # home/away: what the caller said it was
    actor_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    routine_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))  # no FK: outlives the routine
    routine_name: Mapped[str | None] = mapped_column(String(100))


class HistoryGap(Base):
    """A time nothing is known for. scope: "hub" | "zigbee" | an IEEE address. ended_at null = still
    open (one per scope). Gaps in a scope never overlap."""
    __tablename__ = "history_gaps"
    __table_args__ = (
        Index("ix_history_gaps_scope_started", "scope", "started_at"),
        Index("uq_history_gaps_open", "scope", unique=True, postgresql_where=text("ended_at IS NULL")),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    scope: Mapped[str] = mapped_column(String(64), nullable=False)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    ended_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    reason: Mapped[str] = mapped_column(String(32), nullable=False)


class HistoryDeviceDaily(Base):
    """How long a light or plug was on during a home-timezone day (23-25 h). Lights and plugs only:
    never people, rooms, motion or presence."""
    __tablename__ = "history_device_daily"

    ieee: Mapped[str] = mapped_column(String(64), primary_key=True)
    day: Mapped[date] = mapped_column(Date, primary_key=True)
    on_s: Mapped[int] = mapped_column(Integer, nullable=False)
    unknown_s: Mapped[int] = mapped_column(Integer, nullable=False)
    changes: Mapped[int] = mapped_column(Integer, nullable=False)


class HistorySubject(Base):
    """Last known name of a device or room in the history (never people), and when it was removed."""
    __tablename__ = "history_subjects"

    subject: Mapped[str] = mapped_column(String(64), primary_key=True)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    on_time: Mapped[bool] = mapped_column(Boolean, server_default=false(), nullable=False)  # gets daily totals
    removed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class HistoryStatus(Base):
    """The recorder's own bookkeeping (one row, id 1)."""
    __tablename__ = "history_status"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=False)
    last_alive: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    stopped_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))  # clean stop; null while running
    # Summaries are finished up to here. Late data or a gap found later moves them back.
    hourly_done_to: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    daily_done_to: Mapped[date] = mapped_column(Date, nullable=False)
    # Days before this are never rebuilt (moved up when the home timezone changes).
    daily_floor: Mapped[date] = mapped_column(Date, nullable=False)
    timezone: Mapped[str] = mapped_column(String(50), nullable=False)


# ---------------------------------------------------------------- health (gateway health/ package)
# Private to each person: only their own routes read it (never admins), and the assistant only when
# that person turns it on. Values are in one unit per metric (health/metrics.py): kg, m, mg, minutes.
# Times are UTC; local_date is the day it counts towards, in the time zone it was logged in.
# Every row is deleted with its account.

class HealthProfile(Base):
    """Whether health is on for this person (Settings → Account; off by default), what the scale's
    body composition formula needs, scale matching, and goals."""
    __tablename__ = "health_profiles"

    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    enabled: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false(), nullable=False)
    height_cm: Mapped[float | None] = mapped_column(Double)
    birth_date: Mapped[date | None] = mapped_column(Date)
    sex: Mapped[str | None] = mapped_column(String(8))  # "male" | "female" (the formula's two options)
    uses_scale: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false(), nullable=False)
    scale_margin_kg: Mapped[float] = mapped_column(Double, default=3.0, server_default="3", nullable=False)
    start_weight_kg: Mapped[float | None] = mapped_column(Double)  # seeds matching before any weigh-in
    goals: Mapped[dict] = mapped_column(JSONB, default=dict, server_default="{}", nullable=False)
    # Quick-log drinks (health/drinks.py) and which goals count as daily tasks (health/tasks.py).
    # null = the defaults there.
    drinks: Mapped[list | None] = mapped_column(JSONB)
    daily_tasks: Mapped[list | None] = mapped_column(JSONB)
    workout_templates: Mapped[list | None] = mapped_column(JSONB)  # saved workouts (health/templates.py)
    tasks_from: Mapped[date | None] = mapped_column(Date)  # days before this aren't "missed"
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())


class HealthScaleReading(Base):
    """One weigh-in exactly as the scale sent it. id comes from the scale service, so a resend is
    the same row. user_id null = unclaimed (deleted after 7 days). declined_by: user ids who said
    "not me", so it isn't offered to them again."""
    __tablename__ = "health_scale_readings"
    __table_args__ = (Index("ix_health_scale_readings_user_measured", "user_id", "measured_at"),)

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True)
    measured_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    received_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    weight_kg: Mapped[float] = mapped_column(Double, nullable=False)
    impedance: Mapped[int | None] = mapped_column(Integer)
    model: Mapped[str | None] = mapped_column(String(32))
    user_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    assigned_by: Mapped[str | None] = mapped_column(String(8))  # "auto" | "claim"
    assigned_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    declined_by: Mapped[list] = mapped_column(JSONB, default=list, server_default="[]", nullable=False)


class HealthSample(Base):
    """One reading of a metric (health/metrics.py): a weight, a day's steps, a coffee, a mood score.
    dedupe_key: resending the same key replaces the value (an iPhone Shortcut resending a day's
    steps). weighin_id: calculated from that weigh-in, removed with it. deleted_at: soft delete,
    purged after 30 days."""
    __tablename__ = "health_samples"
    __table_args__ = (
        Index("ix_health_samples_user_metric_start", "user_id", "metric", "start_at"),
        Index("ix_health_samples_user_date", "user_id", "local_date"),
        Index("uq_health_samples_user_key", "user_id", "dedupe_key", unique=True,
              postgresql_where=text("dedupe_key IS NOT NULL")),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    metric: Mapped[str] = mapped_column(String(32), nullable=False)
    start_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    end_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    value: Mapped[float] = mapped_column(Double, nullable=False)
    label: Mapped[str | None] = mapped_column(String(50))
    source: Mapped[str] = mapped_column(String(16), nullable=False)  # scale | shortcut | app | assistant | derived
    local_date: Mapped[date] = mapped_column(Date, nullable=False)
    tz: Mapped[str] = mapped_column(String(50), nullable=False)
    dedupe_key: Mapped[str | None] = mapped_column(String(128))
    weighin_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("health_scale_readings.id", ondelete="CASCADE"), index=True)
    formula: Mapped[str | None] = mapped_column(String(32))  # body composition: which calculation made it
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class HealthExercise(Base):
    """One person's exercise list. The defaults (health/exercises.py) are copied in on first use,
    so each person can rename, recategorise or hide them. kind: strength | cardio."""
    __tablename__ = "health_exercises"
    __table_args__ = (UniqueConstraint("user_id", "name", name="uq_health_exercises_user_name"),)

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    kind: Mapped[str] = mapped_column(String(16), nullable=False)
    category: Mapped[str | None] = mapped_column(String(16))  # push | pull | legs | core | full_body | cardio
    equipment: Mapped[str | None] = mapped_column(String(16))
    primary_muscles: Mapped[list] = mapped_column(JSONB, default=list, server_default="[]", nullable=False)
    secondary_muscles: Mapped[list] = mapped_column(JSONB, default=list, server_default="[]", nullable=False)
    builtin_key: Mapped[str | None] = mapped_column(String(48))
    hidden: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false(), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class HealthWorkout(Base):
    """A training session: its exercises are HealthWorkoutEntry rows."""
    __tablename__ = "health_workouts"
    __table_args__ = (Index("ix_health_workouts_user_started", "user_id", "started_at"),)

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    ended_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    local_date: Mapped[date] = mapped_column(Date, nullable=False)
    tz: Mapped[str] = mapped_column(String(50), nullable=False)
    notes: Mapped[str | None] = mapped_column(Text)
    source: Mapped[str] = mapped_column(String(16), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())


class HealthWorkoutEntry(Base):
    """One exercise in a workout. effort: 1-10 for the exercise as a whole. Cardio has distance and
    duration (pace is worked out from them), and a treadmill an incline; strength has HealthSet rows. superset_next: done as a
    superset with the entry after it (position + 1)."""
    __tablename__ = "health_workout_entries"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    workout_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("health_workouts.id", ondelete="CASCADE"), nullable=False, index=True)
    exercise_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("health_exercises.id", ondelete="RESTRICT"), nullable=False, index=True)
    position: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    effort: Mapped[int | None] = mapped_column(SmallInteger)
    distance_m: Mapped[float | None] = mapped_column(Double)
    duration_s: Mapped[int | None] = mapped_column(Integer)
    notes: Mapped[str | None] = mapped_column(Text)
    superset_next: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false(), nullable=False)
    incline_pct: Mapped[float | None] = mapped_column(Double)  # treadmill incline (%), for the fitness estimate


class HealthSet(Base):
    """One set of a strength exercise. A warm-up set is kept for the log but left out of stats,
    records and muscle counts. is_drop: a drop continuing the set before it (lighter weight, no
    rest); the set and its drops count as one set, and drops add only to volume."""
    __tablename__ = "health_sets"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    entry_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("health_workout_entries.id", ondelete="CASCADE"), nullable=False, index=True)
    position: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    reps: Mapped[int | None] = mapped_column(SmallInteger)
    weight_kg: Mapped[float | None] = mapped_column(Double)
    effort: Mapped[int | None] = mapped_column(SmallInteger)
    warmup: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false(), nullable=False)
    is_drop: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false(), nullable=False)


class HealthJournal(Base):
    """One journal entry per person per day. The text is encrypted (health/crypto.py); the word
    count is kept readable so reminders and recaps can tell whether the day's page was written."""
    __tablename__ = "health_journal"

    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    local_date: Mapped[date] = mapped_column(Date, primary_key=True)
    body_enc: Mapped[str] = mapped_column(Text, nullable=False)
    word_count: Mapped[int] = mapped_column(Integer, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())


class HealthPhoto(Base):
    """A progress photo. The image is an encrypted file (health/photos.py) named file_name; the
    database has no image data. angle: front | side | back | legs | other."""
    __tablename__ = "health_photos"
    __table_args__ = (Index("ix_health_photos_user_taken", "user_id", "taken_at"),)

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    taken_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    local_date: Mapped[date] = mapped_column(Date, nullable=False)
    angle: Mapped[str | None] = mapped_column(String(8))
    weighin_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("health_scale_readings.id", ondelete="SET NULL"))
    content_type: Mapped[str] = mapped_column(String(32), nullable=False)
    size_bytes: Mapped[int] = mapped_column(Integer, nullable=False)
    file_name: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
