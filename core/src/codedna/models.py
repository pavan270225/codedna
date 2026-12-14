"""Core data models for CodeDNA."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from pathlib import Path
from typing import Any
import json

from pydantic import BaseModel, ConfigDict


class AttributionLabel(str, Enum):
    """Classification of an edit's origin."""

    HUMAN = "human"
    AI_GENERATED = "ai-generated"
    AI_MODIFIED = "ai-modified"
    AMBIGUOUS = "ambiguous"

    @property
    def color(self) -> str:
        """VS Code gutter decoration color."""
        return {
            AttributionLabel.HUMAN: "#22c55e",      # green-500
            AttributionLabel.AI_GENERATED: "#3b82f6",  # blue-500
            AttributionLabel.AI_MODIFIED: "#f97316",   # orange-500
            AttributionLabel.AMBIGUOUS: "#a855f7",     # purple-500
        }[self]

    @property
    def short(self) -> str:
        """Short label for status bar."""
        return {
            AttributionLabel.HUMAN: "H",
            AttributionLabel.AI_GENERATED: "AI",
            AttributionLabel.AI_MODIFIED: "AIM",
            AttributionLabel.AMBIGUOUS: "?",
        }[self]


@dataclass(slots=True)
class Attribution:
    """A single attributed edit region."""

    file: Path
    start_line: int
    end_line: int
    label: AttributionLabel
    confidence: float  # 0.0 - 1.0
    timestamp: datetime = field(default_factory=datetime.now)
    source_hint: str | None = None  # e.g., "copilot", "cursor", "bulk-paste"
    metadata: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "file": str(self.file),
            "start_line": self.start_line,
            "end_line": self.end_line,
            "label": self.label.value,
            "confidence": self.confidence,
            "timestamp": self.timestamp.isoformat(),
            "source_hint": self.source_hint,
            "metadata": self.metadata,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Attribution:
        return cls(
            file=Path(data["file"]),
            start_line=data["start_line"],
            end_line=data["end_line"],
            label=AttributionLabel(data["label"]),
            confidence=data["confidence"],
            timestamp=datetime.fromisoformat(data["timestamp"]),
            source_hint=data.get("source_hint"),
            metadata=data.get("metadata", {}),
        )

    def __len__(self) -> int:
        return self.end_line - self.start_line + 1


@dataclass(slots=True)
class ProvenanceRegion:
    """A region in a file with provenance metadata."""

    start_line: int
    end_line: int
    label: AttributionLabel
    confidence: float
    author: str | None = None  # e.g., "human", "copilot", "claude"
    rules: list[str] = field(default_factory=list)  # e.g., ["no-secrets", "type-hints"]

    def to_dict(self) -> dict[str, Any]:
        return {
            "start_line": self.start_line,
            "end_line": self.end_line,
            "label": self.label.value,
            "confidence": self.confidence,
            "author": self.author,
            "rules": self.rules,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> ProvenanceRegion:
        return cls(
            start_line=data["start_line"],
            end_line=data["end_line"],
            label=AttributionLabel(data["label"]),
            confidence=data["confidence"],
            author=data.get("author"),
            rules=data.get("rules", []),
        )


@dataclass(slots=True)
class ProvenanceHeader:
    """In-source provenance header (codedna: block)."""

    version: int = 1
    regions: list[ProvenanceRegion] = field(default_factory=list)
    used_by: list[str] = field(default_factory=list)  # agent IDs that read this
    rules: list[str] = field(default_factory=list)    # repo-wide rules
    updated_at: datetime = field(default_factory=datetime.now)

    def to_json(self) -> str:
        return json.dumps({
            "version": self.version,
            "regions": [r.to_dict() for r in self.regions],
            "used_by": self.used_by,
            "rules": self.rules,
            "updated_at": self.updated_at.isoformat(),
        }, separators=(",", ":"))

    @classmethod
    def from_json(cls, json_str: str) -> ProvenanceHeader:
        data = json.loads(json_str)
        return cls(
            version=data.get("version", 1),
            regions=[ProvenanceRegion.from_dict(r) for r in data.get("regions", [])],
            used_by=data.get("used_by", []),
            rules=data.get("rules", []),
            updated_at=datetime.fromisoformat(data["updated_at"]) if "updated_at" in data else datetime.now(),
        )

    def to_comment(self, language: str) -> str:
        """Render as a language-appropriate comment block."""
        json_str = self.to_json()
        comment_map = {
            "python": f"# codedna: {json_str}\n",
            "javascript": f"// codedna: {json_str}\n",
            "typescript": f"// codedna: {json_str}\n",
            "java": f"// codedna: {json_str}\n",
            "go": f"// codedna: {json_str}\n",
            "rust": f"// codedna: {json_str}\n",
            "cpp": f"// codedna: {json_str}\n",
            "c": f"// codedna: {json_str}\n",
            "csharp": f"// codedna: {json_str}\n",
            "ruby": f"# codedna: {json_str}\n",
            "php": f"// codedna: {json_str}\n",
            "swift": f"// codedna: {json_str}\n",
            "kotlin": f"// codedna: {json_str}\n",
            "scala": f"// codedna: {json_str}\n",
            "r": f"# codedna: {json_str}\n",
            "julia": f"# codedna: {json_str}\n",
            "shell": f"# codedna: {json_str}\n",
            "bash": f"# codedna: {json_str}\n",
            "zsh": f"# codedna: {json_str}\n",
            "fish": f"# codedna: {json_str}\n",
            "dockerfile": f"# codedna: {json_str}\n",
            "yaml": f"# codedna: {json_str}\n",
            "yml": f"# codedna: {json_str}\n",
            "toml": f"# codedna: {json_str}\n",
            "ini": f"# codedna: {json_str}\n",
            "cfg": f"# codedna: {json_str}\n",
            "conf": f"# codedna: {json_str}\n",
            "properties": f"# codedna: {json_str}\n",
            "json": f"// codedna: {json_str}\n",
            "html": f"<!-- codedna: {json_str} -->\n",
            "xml": f"<!-- codedna: {json_str} -->\n",
            "markdown": f"<!-- codedna: {json_str} -->\n",
            "md": f"<!-- codedna: {json_str} -->\n",
            "tex": f"% codedna: {json_str}\n",
            "latex": f"% codedna: {json_str}\n",
        }
        return comment_map.get(language.lower(), f"// codedna: {json_str}\n")

    @classmethod
    def detect_language(cls, path: Path) -> str:
        suffix = path.suffix.lower().lstrip(".")
        return suffix if suffix else "text"


# NLP Analysis Models

@dataclass(slots=True)
class SentimentScore:
    """VADER sentiment scores for a commit message."""

    compound: float  # -1 (negative) to 1 (positive)
    positive: float
    neutral: float
    negative: float

    def to_dict(self) -> dict[str, float]:
        return {
            "compound": self.compound,
            "positive": self.positive,
            "neutral": self.neutral,
            "negative": self.negative,
        }

    @classmethod
    def from_dict(cls, data: dict[str, float]) -> SentimentScore:
        return cls(
            compound=data["compound"],
            positive=data["positive"],
            neutral=data["neutral"],
            negative=data["negative"],
        )

    @property
    def label(self) -> str:
        """Human-readable sentiment label."""
        if self.compound >= 0.05:
            return "positive"
        elif self.compound <= -0.05:
            return "negative"
        return "neutral"


@dataclass(slots=True)
class CommitMessageAnalysis:
    """Complete NLP analysis for a single commit message."""

    commit_sha: str
    author_email: str
    author_name: str
    timestamp: datetime
    message: str
    sentiment: SentimentScore
    topics: list[str] = field(default_factory=list)
    topic_probs: list[float] = field(default_factory=list)
    keywords: list[str] = field(default_factory=list)
    message_length: int = 0
    word_count: int = 0

    def to_dict(self) -> dict[str, Any]:
        return {
            "commit_sha": self.commit_sha,
            "author_email": self.author_email,
            "author_name": self.author_name,
            "timestamp": self.timestamp.isoformat(),
            "message": self.message,
            "sentiment": self.sentiment.to_dict(),
            "topics": self.topics,
            "topic_probs": self.topic_probs,
            "keywords": self.keywords,
            "message_length": self.message_length,
            "word_count": self.word_count,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> CommitMessageAnalysis:
        return cls(
            commit_sha=data["commit_sha"],
            author_email=data["author_email"],
            author_name=data["author_name"],
            timestamp=datetime.fromisoformat(data["timestamp"]),
            message=data["message"],
            sentiment=SentimentScore.from_dict(data["sentiment"]),
            topics=data.get("topics", []),
            topic_probs=data.get("topic_probs", []),
            keywords=data.get("keywords", []),
            message_length=data.get("message_length", 0),
            word_count=data.get("word_count", 0),
        )


@dataclass(slots=True)
class TopicModel:
    """A discovered topic from commit messages."""

    topic_id: int
    label: str
    keywords: list[str]
    commit_count: int
    avg_sentiment: float
    representative_messages: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "topic_id": self.topic_id,
            "label": self.label,
            "keywords": self.keywords,
            "commit_count": self.commit_count,
            "avg_sentiment": self.avg_sentiment,
            "representative_messages": self.representative_messages,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> TopicModel:
        return cls(
            topic_id=data["topic_id"],
            label=data["label"],
            keywords=data["keywords"],
            commit_count=data["commit_count"],
            avg_sentiment=data["avg_sentiment"],
            representative_messages=data.get("representative_messages", []),
        )


@dataclass(slots=True)
class TopicDrift:
    """Topic drift over time windows."""

    topic_id: int
    topic_label: str
    windows: list[dict[str, Any]]

    def to_dict(self) -> dict[str, Any]:
        return {
            "topic_id": self.topic_id,
            "topic_label": self.topic_label,
            "windows": self.windows,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> TopicDrift:
        return cls(
            topic_id=data["topic_id"],
            topic_label=data["topic_label"],
            windows=data["windows"],
        )


@dataclass(slots=True)
class KeywordTrend:
    """Trending keywords over time."""

    keyword: str
    windows: list[dict[str, Any]]

    def to_dict(self) -> dict[str, Any]:
        return {
            "keyword": self.keyword,
            "windows": self.windows,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> KeywordTrend:
        return cls(
            keyword=data["keyword"],
            windows=data["windows"],
        )


# Productivity Analysis Models

@dataclass(slots=True)
class ActiveDay:
    """A single day with commit activity."""

    date: datetime
    commit_count: int
    insertions: int
    deletions: int
    active_hours: list[int]  # Hours (0-23) with activity
    is_weekend: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {
            "date": self.date.isoformat(),
            "commit_count": self.commit_count,
            "insertions": self.insertions,
            "deletions": self.deletions,
            "active_hours": self.active_hours,
            "is_weekend": self.is_weekend,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> ActiveDay:
        return cls(
            date=datetime.fromisoformat(data["date"]),
            commit_count=data["commit_count"],
            insertions=data["insertions"],
            deletions=data["deletions"],
            active_hours=data["active_hours"],
            is_weekend=data.get("is_weekend", False),
        )


@dataclass(slots=True)
class TimeOfDayDistribution:
    """Distribution of commits by hour of day."""

    by_hour: dict[int, int]  # hour (0-23) -> commit count
    total_commits: int
    peak_hour: int | None
    peak_count: int
    work_hours_pct: float  # % of commits in work hours (default 9-17)
    late_night_pct: float  # % of commits after 22:00 or before 6:00

    def to_dict(self) -> dict[str, Any]:
        return {
            "by_hour": self.by_hour,
            "total_commits": self.total_commits,
            "peak_hour": self.peak_hour,
            "peak_count": self.peak_count,
            "work_hours_pct": self.work_hours_pct,
            "late_night_pct": self.late_night_pct,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> TimeOfDayDistribution:
        return cls(
            by_hour={int(k): v for k, v in data["by_hour"].items()},
            total_commits=data["total_commits"],
            peak_hour=data.get("peak_hour"),
            peak_count=data["peak_count"],
            work_hours_pct=data["work_hours_pct"],
            late_night_pct=data["late_night_pct"],
        )


@dataclass(slots=True)
class WorkRhythm:
    """Work rhythm regularity metrics."""

    # Regularity scores (0-1)
    daily_regularity: float      # How consistent are daily commit counts
    weekly_regularity: float     # How consistent are weekly patterns
    hourly_regularity: float     # How consistent are hourly patterns

    # Streak metrics
    current_streak: int          # Current consecutive days with commits
    longest_streak: int          # Longest streak in the period
    streak_history: list[int]    # All streak lengths found

    # Weekend vs weekday
    weekend_commit_ratio: float  # weekend commits / total commits
    weekday_avg_commits: float
    weekend_avg_commits: float

    # Work hours adherence
    work_hours_start: int = 9
    work_hours_end: int = 17
    work_hours_adherence: float = 0.0  # % of commits within work hours

    def to_dict(self) -> dict[str, Any]:
        return {
            "daily_regularity": self.daily_regularity,
            "weekly_regularity": self.weekly_regularity,
            "hourly_regularity": self.hourly_regularity,
            "current_streak": self.current_streak,
            "longest_streak": self.longest_streak,
            "streak_history": self.streak_history,
            "weekend_commit_ratio": self.weekend_commit_ratio,
            "weekday_avg_commits": self.weekday_avg_commits,
            "weekend_avg_commits": self.weekend_avg_commits,
            "work_hours_start": self.work_hours_start,
            "work_hours_end": self.work_hours_end,
            "work_hours_adherence": self.work_hours_adherence,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> WorkRhythm:
        return cls(
            daily_regularity=data["daily_regularity"],
            weekly_regularity=data["weekly_regularity"],
            hourly_regularity=data["hourly_regularity"],
            current_streak=data["current_streak"],
            longest_streak=data["longest_streak"],
            streak_history=data["streak_history"],
            weekend_commit_ratio=data["weekend_commit_ratio"],
            weekday_avg_commits=data["weekday_avg_commits"],
            weekend_avg_commits=data["weekend_avg_commits"],
            work_hours_start=data.get("work_hours_start", 9),
            work_hours_end=data.get("work_hours_end", 17),
            work_hours_adherence=data.get("work_hours_adherence", 0.0),
        )


@dataclass(slots=True)
class BurnoutRisk:
    """Burnout risk assessment."""

    risk_score: float            # 0-1, higher = more risk
    risk_level: str              # "low", "moderate", "high", "critical"

    # Contributing factors
    factors: dict[str, float]    # factor_name -> contribution (0-1)

    # Key metrics
    late_night_ratio: float      # commits after 22:00 or before 6:00
    weekend_ratio: float         # commits on weekends
    streak_broken_days: int      # days since last commit (if streak broken)
    avg_daily_commits: float
    max_daily_commits: int
    commit_velocity_change: float  # recent vs earlier period ratio

    # Recommendations
    recommendations: list[str]

    def to_dict(self) -> dict[str, Any]:
        return {
            "risk_score": self.risk_score,
            "risk_level": self.risk_level,
            "factors": self.factors,
            "late_night_ratio": self.late_night_ratio,
            "weekend_ratio": self.weekend_ratio,
            "streak_broken_days": self.streak_broken_days,
            "avg_daily_commits": self.avg_daily_commits,
            "max_daily_commits": self.max_daily_commits,
            "commit_velocity_change": self.commit_velocity_change,
            "recommendations": self.recommendations,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> BurnoutRisk:
        return cls(
            risk_score=data["risk_score"],
            risk_level=data["risk_level"],
            factors=data["factors"],
            late_night_ratio=data["late_night_ratio"],
            weekend_ratio=data["weekend_ratio"],
            streak_broken_days=data["streak_broken_days"],
            avg_daily_commits=data["avg_daily_commits"],
            max_daily_commits=data["max_daily_commits"],
            commit_velocity_change=data["commit_velocity_change"],
            recommendations=data["recommendations"],
        )


@dataclass(slots=True)
class ProductivityMetrics:
    """Complete productivity metrics for an author/repository."""

    author_email: str
    author_name: str
    analysis_period_days: int
    period_start: datetime
    period_end: datetime

    # Core metrics
    total_commits: int
    total_insertions: int
    total_deletions: int
    active_days: int
    active_days_list: list[ActiveDay]

    # Derived metrics
    commits_per_active_day: float
    avg_daily_insertions: float
    avg_daily_deletions: float

    # Components
    time_distribution: TimeOfDayDistribution
    work_rhythm: WorkRhythm
    burnout_risk: BurnoutRisk

    def to_dict(self) -> dict[str, Any]:
        return {
            "author_email": self.author_email,
            "author_name": self.author_name,
            "analysis_period_days": self.analysis_period_days,
            "period_start": self.period_start.isoformat(),
            "period_end": self.period_end.isoformat(),
            "total_commits": self.total_commits,
            "total_insertions": self.total_insertions,
            "total_deletions": self.total_deletions,
            "active_days": self.active_days,
            "active_days_list": [d.to_dict() for d in self.active_days_list],
            "commits_per_active_day": self.commits_per_active_day,
            "avg_daily_insertions": self.avg_daily_insertions,
            "avg_daily_deletions": self.avg_daily_deletions,
            "time_distribution": self.time_distribution.to_dict(),
            "work_rhythm": self.work_rhythm.to_dict(),
            "burnout_risk": self.burnout_risk.to_dict(),
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> ProductivityMetrics:
        return cls(
            author_email=data["author_email"],
            author_name=data["author_name"],
            analysis_period_days=data["analysis_period_days"],
            period_start=datetime.fromisoformat(data["period_start"]),
            period_end=datetime.fromisoformat(data["period_end"]),
            total_commits=data["total_commits"],
            total_insertions=data["total_insertions"],
            total_deletions=data["total_deletions"],
            active_days=data["active_days"],
            active_days_list=[ActiveDay.from_dict(d) for d in data["active_days_list"]],
            commits_per_active_day=data["commits_per_active_day"],
            avg_daily_insertions=data["avg_daily_insertions"],
            avg_daily_deletions=data["avg_daily_deletions"],
            time_distribution=TimeOfDayDistribution.from_dict(data["time_distribution"]),
            work_rhythm=WorkRhythm.from_dict(data["work_rhythm"]),
            burnout_risk=BurnoutRisk.from_dict(data["burnout_risk"]),
        )


# Dashboard Models

@dataclass(slots=True)
class DashboardConfig:
    """Configuration for the dashboard server."""

    host: str = "0.0.0.0"
    port: int = 8080
    cors_origins: list[str] = field(default_factory=lambda: ["*"])
    enable_websocket: bool = True
    log_level: str = "info"

    def to_dict(self) -> dict[str, Any]:
        return {
            "host": self.host,
            "port": self.port,
            "cors_origins": self.cors_origins,
            "enable_websocket": self.enable_websocket,
            "log_level": self.log_level,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> DashboardConfig:
        return cls(
            host=data.get("host", "0.0.0.0"),
            port=data.get("port", 8080),
            cors_origins=data.get("cors_origins", ["*"]),
            enable_websocket=data.get("enable_websocket", True),
            log_level=data.get("log_level", "info"),
        )


class APIResponse(BaseModel):
    """Standard API response wrapper."""

    model_config = ConfigDict(extra="allow")

    success: bool
    data: Any = None
    error: str | None = None
    timestamp: str = field(default_factory=lambda: datetime.now().isoformat())

    def to_dict(self) -> dict[str, Any]:
        return {
            "success": self.success,
            "data": self.data,
            "error": self.error,
            "timestamp": self.timestamp,
        }


class WebSocketMessage(BaseModel):
    """WebSocket message format for real-time updates."""

    model_config = ConfigDict(extra="allow")

    type: str  # "attribution_update", "ratio_update", "anomaly_alert", "productivity_update"
    payload: dict[str, Any]
    timestamp: str = field(default_factory=lambda: datetime.now().isoformat())

    def to_dict(self) -> dict[str, Any]:
        return {
            "type": self.type,
            "payload": self.payload,
            "timestamp": self.timestamp,
        }


class TimeSeriesData(BaseModel):
    """Time series data point for charts."""

    model_config = ConfigDict(extra="allow")

    timestamp: str
    value: float
    label: str | None = None
    metadata: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "timestamp": self.timestamp,
            "value": self.value,
            "label": self.label,
            "metadata": self.metadata,
        }


class HeatmapData(BaseModel):
    """Heatmap data for calendar-style visualizations."""

    model_config = ConfigDict(extra="allow")

    date: str  # ISO date string
    value: float
    label: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "date": self.date,
            "value": self.value,
            "label": self.label,
        }
