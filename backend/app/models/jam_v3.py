"""JAM v3 result tables: per-window features and the six-dimension scores."""
from datetime import datetime
from typing import Optional

from sqlalchemy import JSON, DateTime, Float, ForeignKey, Integer, String, func
from sqlalchemy.orm import Mapped, mapped_column

from app.database.engine import Base


class JamWindow(Base):
    __tablename__ = "jam_windows"

    id: Mapped[int] = mapped_column(primary_key=True)
    session_id: Mapped[int] = mapped_column(ForeignKey("sessions.id", ondelete="CASCADE"), index=True)
    idx: Mapped[int] = mapped_column(Integer, nullable=False)
    start_s: Mapped[float] = mapped_column(Float, nullable=False)
    end_s: Mapped[float] = mapped_column(Float, nullable=False)
    metrics: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    arousal: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    dominance: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    valence: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    stutter: Mapped[Optional[dict]] = mapped_column(JSON, nullable=True)
    state: Mapped[Optional[str]] = mapped_column(String(32), nullable=True)
    state_conf: Mapped[Optional[float]] = mapped_column(Float, nullable=True)


class JamScore(Base):
    __tablename__ = "jam_scores"

    session_id: Mapped[int] = mapped_column(ForeignKey("sessions.id", ondelete="CASCADE"), primary_key=True)
    fluency: Mapped[float] = mapped_column(Float, nullable=False)
    pace: Mapped[float] = mapped_column(Float, nullable=False)
    pausing: Mapped[float] = mapped_column(Float, nullable=False)
    prosody: Mapped[Optional[float]] = mapped_column(Float, nullable=True)  # null = not measured
    confidence: Mapped[Optional[float]] = mapped_column(Float, nullable=True)  # null = not measured
    content: Mapped[float] = mapped_column(Float, nullable=False)
    overall: Mapped[float] = mapped_column(Float, nullable=False)
    legacy_score: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    evidence: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    narrative: Mapped[Optional[dict]] = mapped_column(JSON, nullable=True)
    stt_provider: Mapped[Optional[str]] = mapped_column(String(32), nullable=True)
    llm_provider: Mapped[Optional[str]] = mapped_column(String(32), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now(), nullable=False)
