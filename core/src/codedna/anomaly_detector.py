"""Anomaly detection on commit patterns using Isolation Forest."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any
import json
import math
import warnings

import numpy as np
from sklearn.ensemble import IsolationForest

from .models import Attribution, AttributionLabel
from .git_analytics import GitCommit


@dataclass(slots=True)
class AnomalyConfig:
    """Configuration for anomaly detection."""

    # Isolation Forest contamination parameter (expected fraction of outliers)
    contamination: float = 0.1
    # Number of estimators in the ensemble
    n_estimators: int = 100
    # Maximum samples to draw for each tree
    max_samples: int | float = "auto"
    # Random state for reproducibility
    random_state: int | None = 42
    # Time window for analysis (days)
    window_days: int = 7
    # Minimum commits required for detection
    min_commits: int = 10
    # Late-night threshold (hour, 0-23)
    late_night_hour: int = 22
    # Burst threshold: commits per hour
    burst_threshold: float = 5.0
    # Gap threshold: days without commits
    gap_threshold_days: float = 14.0


@dataclass(slots=True)
class CommitPattern:
    """Extracted features from a commit for anomaly detection."""

    sha: str
    author_email: str
    author_name: str
    timestamp: datetime
    hour_of_day: int
    day_of_week: int  # 0=Monday
    is_late_night: bool
    files_changed: int
    insertions: int
    deletions: int
    total_changes: int
    message_length: int
    is_merge: bool
    time_since_last_commit_hours: float | None = None

    def to_feature_vector(self) -> list[float]:
        """Convert to feature vector for ML model."""
        return [
            float(self.hour_of_day),
            float(self.day_of_week),
            float(self.files_changed),
            float(self.insertions),
            float(self.deletions),
            float(self.total_changes),
            float(self.message_length),
            float(self.is_merge),
            float(self.is_late_night),
            self.time_since_last_commit_hours or 0.0,
        ]

    @classmethod
    def from_git_commit(
        cls,
        commit: GitCommit,
        time_since_last: float | None = None,
    ) -> CommitPattern:
        """Create CommitPattern from GitCommit."""
        return cls(
            sha=commit.sha,
            author_email=commit.author_email,
            author_name=commit.author_name,
            timestamp=commit.author_date,
            hour_of_day=commit.author_date.hour,
            day_of_week=commit.author_date.weekday(),
            is_late_night=commit.author_date.hour >= 22 or commit.author_date.hour <= 4,
            files_changed=commit.files_changed,
            insertions=commit.insertions,
            deletions=commit.deletions,
            total_changes=commit.insertions + commit.deletions,
            message_length=len(commit.message),
            is_merge="merge" in commit.message.lower() or "pull request" in commit.message.lower(),
            time_since_last_commit_hours=time_since_last,
        )


@dataclass(slots=True)
class TimeWindowAnomaly:
    """Anomaly detected in a specific time window."""

    window_start: datetime
    window_end: datetime
    author_email: str
    author_name: str
    anomaly_score: float  # -1 (normal) to 1 (anomalous)
    is_anomaly: bool
    commit_count: int
    feature_contributions: dict[str, float] = field(default_factory=dict)
    flagged_commits: list[str] = field(default_factory=list)  # SHAs of anomalous commits

    def to_dict(self) -> dict[str, Any]:
        return {
            "window_start": self.window_start.isoformat(),
            "window_end": self.window_end.isoformat(),
            "author_email": self.author_email,
            "author_name": self.author_name,
            "anomaly_score": self.anomaly_score,
            "is_anomaly": self.is_anomaly,
            "commit_count": self.commit_count,
            "feature_contributions": self.feature_contributions,
            "flagged_commits": self.flagged_commits,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> TimeWindowAnomaly:
        return cls(
            window_start=datetime.fromisoformat(data["window_start"]),
            window_end=datetime.fromisoformat(data["window_end"]),
            author_email=data["author_email"],
            author_name=data["author_name"],
            anomaly_score=data["anomaly_score"],
            is_anomaly=data["is_anomaly"],
            commit_count=data["commit_count"],
            feature_contributions=data.get("feature_contributions", {}),
            flagged_commits=data.get("flagged_commits", []),
        )


@dataclass(slots=True)
class AnomalyResult:
    """Complete anomaly detection result."""

    repo_path: str
    analysis_window_days: int
    total_commits_analyzed: int
    total_anomalies: int
    anomalies_by_author: dict[str, int]  # author_email -> count
    anomalies_by_type: dict[str, int]  # type -> count
    window_anomalies: list[TimeWindowAnomaly]
    commit_anomalies: list[dict[str, Any]]  # Individual commit anomaly scores
    generated_at: datetime = field(default_factory=datetime.now)
    config: AnomalyConfig | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "repo_path": self.repo_path,
            "analysis_window_days": self.analysis_window_days,
            "total_commits_analyzed": self.total_commits_analyzed,
            "total_anomalies": self.total_anomalies,
            "anomalies_by_author": self.anomalies_by_author,
            "anomalies_by_type": self.anomalies_by_type,
            "window_anomalies": [a.to_dict() for a in self.window_anomalies],
            "commit_anomalies": self.commit_anomalies,
            "generated_at": self.generated_at.isoformat(),
            "config": {
                "contamination": self.config.contamination if self.config else 0.1,
                "window_days": self.config.window_days if self.config else 7,
                "late_night_hour": self.config.late_night_hour if self.config else 22,
                "burst_threshold": self.config.burst_threshold if self.config else 5.0,
                "gap_threshold_days": self.config.gap_threshold_days if self.config else 14.0,
            } if self.config else None,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> AnomalyResult:
        config = None
        if data.get("config"):
            c = data["config"]
            config = AnomalyConfig(
                contamination=c.get("contamination", 0.1),
                window_days=c.get("window_days", 7),
                late_night_hour=c.get("late_night_hour", 22),
                burst_threshold=c.get("burst_threshold", 5.0),
                gap_threshold_days=c.get("gap_threshold_days", 14.0),
            )
        return cls(
            repo_path=data["repo_path"],
            analysis_window_days=data["analysis_window_days"],
            total_commits_analyzed=data["total_commits_analyzed"],
            total_anomalies=data["total_anomalies"],
            anomalies_by_author=data["anomalies_by_author"],
            anomalies_by_type=data["anomalies_by_type"],
            window_anomalies=[TimeWindowAnomaly.from_dict(a) for a in data.get("window_anomalies", [])],
            commit_anomalies=data.get("commit_anomalies", []),
            generated_at=datetime.fromisoformat(data["generated_at"]),
            config=config,
        )


class AnomalyDetector:
    """Isolation Forest-based anomaly detector for commit patterns."""

    FEATURE_NAMES = [
        "hour_of_day",
        "day_of_week",
        "files_changed",
        "insertions",
        "deletions",
        "total_changes",
        "message_length",
        "is_merge",
        "is_late_night",
        "time_since_last_commit_hours",
    ]

    def __init__(self, config: AnomalyConfig | None = None):
        self.config = config or AnomalyConfig()
        self._model: IsolationForest | None = None
        self._is_fitted = False

    def _prepare_features(self, commits: list[GitCommit]) -> tuple[np.ndarray, list[CommitPattern]]:
        """Extract feature vectors from commits."""
        patterns = []
        sorted_commits = sorted(commits, key=lambda c: c.author_date)

        for i, commit in enumerate(sorted_commits):
            time_since_last = None
            if i > 0:
                delta = commit.author_date - sorted_commits[i - 1].author_date
                time_since_last = delta.total_seconds() / 3600.0

            pattern = CommitPattern.from_git_commit(commit, time_since_last)
            patterns.append(pattern)

        if not patterns:
            return np.array([]), []

        features = np.array([p.to_feature_vector() for p in patterns])
        return features, patterns

    def fit(self, commits: list[GitCommit]) -> AnomalyDetector:
        """Fit the Isolation Forest model on commit data."""
        if len(commits) < self.config.min_commits:
            warnings.warn(
                f"Insufficient commits ({len(commits)}) for anomaly detection. "
                f"Minimum required: {self.config.min_commits}"
            )
            return self

        features, _ = self._prepare_features(commits)
        if features.size == 0:
            return self

        # Handle NaN values
        features = np.nan_to_num(features, nan=0.0, posinf=1e6, neginf=-1e6)

        self._model = IsolationForest(
            contamination=self.config.contamination,
            n_estimators=self.config.n_estimators,
            max_samples=self.config.max_samples,
            random_state=self.config.random_state,
        )
        self._model.fit(features)
        self._is_fitted = True
        return self

    def predict(self, commits: list[GitCommit]) -> list[dict[str, Any]]:
        """Predict anomaly scores for commits."""
        if not self._is_fitted or self._model is None:
            self.fit(commits)

        if not self._is_fitted:
            # Return neutral scores if not enough data
            return [
                {"sha": c.sha, "anomaly_score": 0.0, "is_anomaly": False}
                for c in commits
            ]

        features, patterns = self._prepare_features(commits)
        if features.size == 0:
            return []

        features = np.nan_to_num(features, nan=0.0, posinf=1e6, neginf=-1e6)

        # Get anomaly scores (negative = more anomalous)
        scores = self._model.score_samples(features)
        # Convert to 0-1 scale where 1 = anomalous
        # Isolation Forest: lower score = more anomalous
        min_score, max_score = scores.min(), scores.max()
        if max_score > min_score:
            normalized = 1.0 - (scores - min_score) / (max_score - min_score)
        else:
            normalized = np.zeros_like(scores)

        # Get predictions (-1 = anomaly, 1 = normal)
        predictions = self._model.predict(features)
        is_anomaly = predictions == -1

        results = []
        for i, (pattern, score, anomaly) in enumerate(zip(patterns, normalized, is_anomaly)):
            # Determine anomaly type
            anomaly_types = []
            if pattern.is_late_night:
                anomaly_types.append("late_night")
            if pattern.time_since_last_commit_hours and pattern.time_since_last_commit_hours > self.config.gap_threshold_days * 24:
                anomaly_types.append("large_gap")
            if pattern.files_changed > 20 or pattern.total_changes > 500:
                anomaly_types.append("large_commit")
            if anomaly and not anomaly_types:
                anomaly_types.append("pattern_deviation")

            results.append({
                "sha": pattern.sha,
                "author_email": pattern.author_email,
                "author_name": pattern.author_name,
                "timestamp": pattern.timestamp.isoformat(),
                "anomaly_score": float(score),
                "is_anomaly": bool(anomaly),
                "anomaly_types": anomaly_types,
                "features": {name: float(val) for name, val in zip(self.FEATURE_NAMES, pattern.to_feature_vector())},
            })

        return results

    def detect_anomalies(
        self,
        repo_path: Path | str,
        since: datetime | None = None,
        until: datetime | None = None,
        author_email: str | None = None,
    ) -> AnomalyResult:
        """Run full anomaly detection on a repository."""
        from .git_analytics import GitAnalytics

        repo_path = Path(repo_path)
        analytics = GitAnalytics(repo_path)
        commits = analytics.fetch_git_history(since=since, until=until, author=author_email)

        if not commits:
            return AnomalyResult(
                repo_path=str(repo_path),
                analysis_window_days=self.config.window_days,
                total_commits_analyzed=0,
                total_anomalies=0,
                anomalies_by_author={},
                anomalies_by_type={},
                window_anomalies=[],
                commit_anomalies=[],
                config=self.config,
            )

        # Fit and predict
        self.fit(commits)
        commit_results = self.predict(commits)

        # Analyze time windows
        window_anomalies = self._analyze_time_windows(commits, commit_results)

        # Aggregate statistics
        total_anomalies = sum(1 for r in commit_results if r["is_anomaly"])
        anomalies_by_author: dict[str, int] = {}
        anomalies_by_type: dict[str, int] = {}

        for r in commit_results:
            if r["is_anomaly"]:
                anomalies_by_author[r["author_email"]] = anomalies_by_author.get(r["author_email"], 0) + 1
                for atype in r["anomaly_types"]:
                    anomalies_by_type[atype] = anomalies_by_type.get(atype, 0) + 1

        return AnomalyResult(
            repo_path=str(repo_path),
            analysis_window_days=self.config.window_days,
            total_commits_analyzed=len(commits),
            total_anomalies=total_anomalies,
            anomalies_by_author=anomalies_by_author,
            anomalies_by_type=anomalies_by_type,
            window_anomalies=window_anomalies,
            commit_anomalies=commit_results,
            config=self.config,
        )

    def _analyze_time_windows(
        self,
        commits: list[GitCommit],
        commit_results: list[dict[str, Any]],
    ) -> list[TimeWindowAnomaly]:
        """Analyze anomalies in sliding time windows."""
        if not commits:
            return []

        # Group commits by author and time window
        window_size = timedelta(days=self.config.window_days)
        sorted_commits = sorted(commits, key=lambda c: c.author_date)
        commit_map = {r["sha"]: r for r in commit_results}

        # Get unique authors
        authors = {}
        for c in sorted_commits:
            key = c.author_email
            if key not in authors:
                authors[key] = {"name": c.author_name, "commits": []}
            authors[key]["commits"].append(c)

        window_anomalies = []

        for author_email, data in authors.items():
            author_commits = data["commits"]
            if len(author_commits) < 2:
                continue

            # Sliding window analysis
            start = author_commits[0].author_date
            end = author_commits[-1].author_date
            current_start = start

            while current_start <= end:
                current_end = current_start + window_size
                window_commits = [c for c in author_commits if current_start <= c.author_date < current_end]

                if len(window_commits) >= 2:
                    # Calculate window anomaly score
                    window_scores = [
                        commit_map.get(c.sha, {}).get("anomaly_score", 0.0)
                        for c in window_commits
                    ]
                    avg_score = sum(window_scores) / len(window_scores) if window_scores else 0.0
                    max_score = max(window_scores) if window_scores else 0.0

                    # Determine feature contributions for this window
                    feature_contributions = self._calculate_feature_contributions(window_commits)

                    # Flag individual anomalous commits
                    flagged = [
                        c.sha for c in window_commits
                        if commit_map.get(c.sha, {}).get("is_anomaly", False)
                    ]

                    is_anomaly = max_score > 0.5 or len(flagged) > 0

                    window_anomalies.append(TimeWindowAnomaly(
                        window_start=current_start,
                        window_end=current_end,
                        author_email=author_email,
                        author_name=data["name"],
                        anomaly_score=float(max_score),
                        is_anomaly=is_anomaly,
                        commit_count=len(window_commits),
                        feature_contributions=feature_contributions,
                        flagged_commits=flagged,
                    ))

                current_start += window_size / 2  # 50% overlap

        return window_anomalies

    def _calculate_feature_contributions(self, commits: list[GitCommit]) -> dict[str, float]:
        """Calculate which features contribute most to anomalies in a window."""
        if not commits:
            return {}

        contributions = {name: 0.0 for name in self.FEATURE_NAMES}

        for c in commits:
            hour = c.author_date.hour
            day = c.author_date.weekday()
            is_late = hour >= 22 or hour <= 4
            total_changes = c.insertions + c.deletions

            contributions["hour_of_day"] += 1.0 if is_late else 0.0
            contributions["day_of_week"] += 1.0 if day >= 5 else 0.0  # Weekend
            contributions["files_changed"] += min(c.files_changed / 10.0, 1.0)
            contributions["insertions"] += min(c.insertions / 100.0, 1.0)
            contributions["deletions"] += min(c.deletions / 100.0, 1.0)
            contributions["total_changes"] += min(total_changes / 200.0, 1.0)
            contributions["message_length"] += min(len(c.message) / 100.0, 1.0)
            contributions["is_merge"] += 1.0 if "merge" in c.message.lower() else 0.0
            contributions["is_late_night"] += 1.0 if is_late else 0.0

        # Normalize by commit count
        n = len(commits)
        return {k: round(v / n, 3) for k, v in contributions.items()}

    def get_anomaly_summary(self, result: AnomalyResult) -> dict[str, Any]:
        """Generate a human-readable summary of anomaly results."""
        if result.total_commits_analyzed == 0:
            return {"message": "No commits analyzed"}

        anomaly_rate = result.total_anomalies / result.total_commits_analyzed * 100

        # Top anomalous authors
        top_authors = sorted(
            result.anomalies_by_author.items(),
            key=lambda x: x[1],
            reverse=True
        )[:5]

        # Anomaly type breakdown
        type_breakdown = result.anomalies_by_type

        # Time window summary
        anomalous_windows = [w for w in result.window_anomalies if w.is_anomaly]

        return {
            "total_commits": result.total_commits_analyzed,
            "total_anomalies": result.total_anomalies,
            "anomaly_rate_pct": round(anomaly_rate, 2),
            "top_anomalous_authors": [
                {"author": email, "count": count} for email, count in top_authors
            ],
            "anomaly_types": type_breakdown,
            "anomalous_windows": len(anomalous_windows),
            "window_anomaly_rate": round(len(anomalous_windows) / max(len(result.window_anomalies), 1) * 100, 2),
            "analysis_period_days": result.analysis_window_days,
        }

    def get_anomalies_for_author(
        self,
        result: AnomalyResult,
        author_email: str,
    ) -> dict[str, Any]:
        """Filter anomaly results for a specific author."""
        author_commits = [
            c for c in result.commit_anomalies
            if c.get("author_email") == author_email
        ]
        author_windows = [
            w.to_dict() for w in result.window_anomalies
            if w.author_email == author_email
        ]

        return {
            "author_email": author_email,
            "commit_anomalies": author_commits,
            "window_anomalies": author_windows,
            "total_commits": len(author_commits),
            "anomalous_commits": sum(1 for c in author_commits if c.get("is_anomaly", False)),
        }