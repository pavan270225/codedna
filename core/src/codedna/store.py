"""SQLite-backed attribution store."""

from __future__ import annotations

import json
import sqlite3
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from typing import Iterator

from .models import (
    Attribution,
    AttributionLabel,
    ProductivityMetrics,
    WorkRhythm,
    BurnoutRisk,
    ActiveDay,
    TimeOfDayDistribution,
)
from .git_analytics import GitCommit
from .anomaly_detector import AnomalyResult, AnomalyConfig, TimeWindowAnomaly


SCHEMA = """
CREATE TABLE IF NOT EXISTS attributions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    file TEXT NOT NULL,
    start_line INTEGER NOT NULL,
    end_line INTEGER NOT NULL,
    label TEXT NOT NULL,
    confidence REAL NOT NULL,
    timestamp TEXT NOT NULL,
    source_hint TEXT,
    metadata TEXT DEFAULT '{}'
);

CREATE INDEX IF NOT EXISTS idx_attributions_file ON attributions(file);
CREATE INDEX IF NOT EXISTS idx_attributions_timestamp ON attributions(timestamp);

CREATE TABLE IF NOT EXISTS git_commits (
    sha TEXT PRIMARY KEY,
    author_name TEXT NOT NULL,
    author_email TEXT NOT NULL,
    author_date TEXT NOT NULL,
    committer_name TEXT NOT NULL,
    committer_email TEXT NOT NULL,
    committer_date TEXT NOT NULL,
    message TEXT NOT NULL,
    files_changed INTEGER NOT NULL,
    insertions INTEGER NOT NULL,
    deletions INTEGER NOT NULL,
    file_stats TEXT DEFAULT '{}'
);

CREATE INDEX IF NOT EXISTS idx_git_commits_author_date ON git_commits(author_date);
CREATE INDEX IF NOT EXISTS idx_git_commits_author_email ON git_commits(author_email);

CREATE TABLE IF NOT EXISTS anomaly_results (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    repo_path TEXT NOT NULL,
    analysis_window_days INTEGER NOT NULL,
    total_commits_analyzed INTEGER NOT NULL,
    total_anomalies INTEGER NOT NULL,
    anomalies_by_author TEXT DEFAULT '{}',
    anomalies_by_type TEXT DEFAULT '{}',
    window_anomalies TEXT DEFAULT '[]',
    commit_anomalies TEXT DEFAULT '[]',
    config TEXT DEFAULT '{}',
    generated_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_anomaly_results_repo ON anomaly_results(repo_path);
CREATE INDEX IF NOT EXISTS idx_anomaly_results_generated ON anomaly_results(generated_at);

CREATE TABLE IF NOT EXISTS productivity_metrics (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    repo_path TEXT NOT NULL,
    author_email TEXT NOT NULL,
    author_name TEXT NOT NULL,
    analysis_period_days INTEGER NOT NULL,
    period_start TEXT NOT NULL,
    period_end TEXT NOT NULL,
    total_commits INTEGER NOT NULL,
    total_insertions INTEGER NOT NULL,
    total_deletions INTEGER NOT NULL,
    active_days INTEGER NOT NULL,
    commits_per_active_day REAL NOT NULL,
    avg_daily_insertions REAL NOT NULL,
    avg_daily_deletions REAL NOT NULL,
    time_distribution TEXT NOT NULL,
    work_rhythm TEXT NOT NULL,
    burnout_risk TEXT NOT NULL,
    active_days_list TEXT NOT NULL,
    config TEXT DEFAULT '{}',
    generated_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_productivity_repo ON productivity_metrics(repo_path);
CREATE INDEX IF NOT EXISTS idx_productivity_author ON productivity_metrics(author_email);
CREATE INDEX IF NOT EXISTS idx_productivity_generated ON productivity_metrics(generated_at);
"""


class Store:
    """Persistent attribution store using SQLite."""

    def __init__(self, db_path: Path | None = None):
        if db_path is None:
            db_path = Path.home() / ".codedna" / "attributions.db"
        self.db_path = db_path
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_db()

    def _init_db(self) -> None:
        with self._conn() as conn:
            conn.executescript(SCHEMA)

    @contextmanager
    def _conn(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        try:
            yield conn
            conn.commit()
        finally:
            conn.close()

    def add(self, attr: Attribution) -> int:
        with self._conn() as conn:
            cur = conn.execute(
                """
                INSERT INTO attributions (file, start_line, end_line, label, confidence, timestamp, source_hint, metadata)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    str(attr.file),
                    attr.start_line,
                    attr.end_line,
                    attr.label.value,
                    attr.confidence,
                    attr.timestamp.isoformat(),
                    attr.source_hint,
                    json.dumps(attr.metadata),
                ),
            )
            rowid = cur.lastrowid
            assert rowid is not None
            return rowid

    def add_batch(self, attrs: list[Attribution]) -> list[int]:
        with self._conn() as conn:
            ids = []
            for a in attrs:
                cur = conn.execute(
                    """
                    INSERT INTO attributions (file, start_line, end_line, label, confidence, timestamp, source_hint, metadata)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        str(a.file),
                        a.start_line,
                        a.end_line,
                        a.label.value,
                        a.confidence,
                        a.timestamp.isoformat(),
                        a.source_hint,
                        json.dumps(a.metadata),
                    ),
                )
                rowid = cur.lastrowid
                assert rowid is not None
                ids.append(rowid)
            return ids

    def get_for_file(self, file: Path) -> list[Attribution]:
        with self._conn() as conn:
            rows = conn.execute(
                "SELECT * FROM attributions WHERE file = ? ORDER BY start_line",
                (str(file),),
            ).fetchall()
            return [self._row_to_attr(row) for row in rows]

    def get_all(self) -> list[Attribution]:
        with self._conn() as conn:
            rows = conn.execute(
                "SELECT * FROM attributions ORDER BY timestamp"
            ).fetchall()
            return [self._row_to_attr(row) for row in rows]

    def get_ratio(self, file: Path | None = None) -> tuple[int, int]:
        """Return (human_lines, ai_lines) for a file or globally."""
        with self._conn() as conn:
            if file:
                rows = conn.execute(
                    "SELECT label, start_line, end_line FROM attributions WHERE file = ?",
                    (str(file),),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT label, start_line, end_line FROM attributions"
                ).fetchall()

            human = 0
            ai = 0
            for row in rows:
                lines = row["end_line"] - row["start_line"] + 1
                label = AttributionLabel(row["label"])
                if label == AttributionLabel.HUMAN:
                    human += lines
                else:
                    ai += lines
            return (human, ai)

    def clear(self) -> None:
        with self._conn() as conn:
            conn.execute("DELETE FROM attributions")

    def clear_git_commits(self) -> None:
        with self._conn() as conn:
            conn.execute("DELETE FROM git_commits")

    # Git commit methods
    def add_git_commit(self, commit: GitCommit) -> bool:
        """Add a git commit. Returns True if inserted, False if already exists."""
        with self._conn() as conn:
            try:
                conn.execute(
                    """
                    INSERT INTO git_commits (sha, author_name, author_email, author_date, committer_name, committer_email, committer_date, message, files_changed, insertions, deletions, file_stats)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        commit.sha,
                        commit.author_name,
                        commit.author_email,
                        commit.author_date.isoformat(),
                        commit.committer_name,
                        commit.committer_email,
                        commit.committer_date.isoformat(),
                        commit.message,
                        commit.files_changed,
                        commit.insertions,
                        commit.deletions,
                        json.dumps(commit.file_stats),
                    ),
                )
                return True
            except sqlite3.IntegrityError:
                return False  # Already exists

    def add_git_commits_batch(self, commits: list[GitCommit]) -> int:
        """Add multiple git commits. Returns count of newly inserted commits."""
        inserted = 0
        with self._conn() as conn:
            for c in commits:
                try:
                    conn.execute(
                        """
                        INSERT INTO git_commits (sha, author_name, author_email, author_date, committer_name, committer_email, committer_date, message, files_changed, insertions, deletions, file_stats)
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            c.sha,
                            c.author_name,
                            c.author_email,
                            c.author_date.isoformat(),
                            c.committer_name,
                            c.committer_email,
                            c.committer_date.isoformat(),
                            c.message,
                            c.files_changed,
                            c.insertions,
                            c.deletions,
                            json.dumps(c.file_stats),
                        ),
                    )
                    inserted += 1
                except sqlite3.IntegrityError:
                    pass  # Already exists
        return inserted

    def get_git_commits(
        self,
        since: datetime | None = None,
        until: datetime | None = None,
        author_email: str | None = None,
        limit: int | None = None,
    ) -> list[GitCommit]:
        """Get git commits with optional filters."""
        query = "SELECT * FROM git_commits WHERE 1=1"
        params: list[Any] = []

        if since:
            query += " AND author_date >= ?"
            params.append(since.isoformat())
        if until:
            query += " AND author_date <= ?"
            params.append(until.isoformat())
        if author_email:
            query += " AND author_email = ?"
            params.append(author_email)

        query += " ORDER BY author_date DESC"

        if limit:
            query += " LIMIT ?"
            params.append(limit)

        with self._conn() as conn:
            rows = conn.execute(query, params).fetchall()
            return [self._row_to_git_commit(row) for row in rows]

    def get_git_commit_count(self) -> int:
        """Get total number of stored git commits."""
        with self._conn() as conn:
            row = conn.execute("SELECT COUNT(*) as cnt FROM git_commits").fetchone()
            return row["cnt"] if row else 0

    def _row_to_git_commit(self, row: sqlite3.Row) -> GitCommit:
        import json
        return GitCommit(
            sha=row["sha"],
            author_name=row["author_name"],
            author_email=row["author_email"],
            author_date=datetime.fromisoformat(row["author_date"]),
            committer_name=row["committer_name"],
            committer_email=row["committer_email"],
            committer_date=datetime.fromisoformat(row["committer_date"]),
            message=row["message"],
            files_changed=row["files_changed"],
            insertions=row["insertions"],
            deletions=row["deletions"],
            file_stats=json.loads(row["file_stats"]) if row["file_stats"] else {},
        )

    def _row_to_attr(self, row: sqlite3.Row) -> Attribution:
        import json
        return Attribution(
            file=Path(row["file"]),
            start_line=row["start_line"],
            end_line=row["end_line"],
            label=AttributionLabel(row["label"]),
            confidence=row["confidence"],
            timestamp=datetime.fromisoformat(row["timestamp"]),
            source_hint=row["source_hint"],
            metadata=json.loads(row["metadata"]) if row["metadata"] else {},
        )

    # Anomaly result methods
    def add_anomaly_result(self, result: AnomalyResult) -> int:
        """Persist an anomaly detection result."""
        with self._conn() as conn:
            cur = conn.execute(
                """
                INSERT INTO anomaly_results (
                    repo_path, analysis_window_days, total_commits_analyzed,
                    total_anomalies, anomalies_by_author, anomalies_by_type,
                    window_anomalies, commit_anomalies, config, generated_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    result.repo_path,
                    result.analysis_window_days,
                    result.total_commits_analyzed,
                    result.total_anomalies,
                    json.dumps(result.anomalies_by_author),
                    json.dumps(result.anomalies_by_type),
                    json.dumps([a.to_dict() for a in result.window_anomalies]),
                    json.dumps(result.commit_anomalies),
                    json.dumps({
                        "contamination": result.config.contamination if result.config else 0.1,
                        "window_days": result.config.window_days if result.config else 7,
                        "late_night_hour": result.config.late_night_hour if result.config else 22,
                        "burst_threshold": result.config.burst_threshold if result.config else 5.0,
                        "gap_threshold_days": result.config.gap_threshold_days if result.config else 14.0,
                    } if result.config else {}),
                    result.generated_at.isoformat(),
                ),
            )
            rowid = cur.lastrowid
            assert rowid is not None
            return rowid

    def get_anomaly_results(
        self,
        repo_path: str | None = None,
        since: datetime | None = None,
        until: datetime | None = None,
        limit: int | None = None,
    ) -> list[AnomalyResult]:
        """Get anomaly results with optional filters."""
        query = "SELECT * FROM anomaly_results WHERE 1=1"
        params: list[Any] = []

        if repo_path:
            query += " AND repo_path = ?"
            params.append(repo_path)
        if since:
            query += " AND generated_at >= ?"
            params.append(since.isoformat())
        if until:
            query += " AND generated_at <= ?"
            params.append(until.isoformat())

        query += " ORDER BY generated_at DESC"

        if limit:
            query += " LIMIT ?"
            params.append(limit)

        with self._conn() as conn:
            rows = conn.execute(query, params).fetchall()
            return [self._row_to_anomaly_result(row) for row in rows]

    def get_latest_anomaly_result(self, repo_path: str) -> AnomalyResult | None:
        """Get the most recent anomaly result for a repo."""
        with self._conn() as conn:
            row = conn.execute(
                "SELECT * FROM anomaly_results WHERE repo_path = ? ORDER BY generated_at DESC LIMIT 1",
                (repo_path,),
            ).fetchone()
            if row:
                return self._row_to_anomaly_result(row)
            return None

    def clear_anomaly_results(self, repo_path: str | None = None) -> None:
        """Clear anomaly results, optionally for a specific repo."""
        with self._conn() as conn:
            if repo_path:
                conn.execute("DELETE FROM anomaly_results WHERE repo_path = ?", (repo_path,))
            else:
                conn.execute("DELETE FROM anomaly_results")

    def _row_to_anomaly_result(self, row: sqlite3.Row) -> AnomalyResult:
        import json
        config_data = json.loads(row["config"]) if row["config"] else {}
        config = AnomalyConfig(
            contamination=config_data.get("contamination", 0.1),
            window_days=config_data.get("window_days", 7),
            late_night_hour=config_data.get("late_night_hour", 22),
            burst_threshold=config_data.get("burst_threshold", 5.0),
            gap_threshold_days=config_data.get("gap_threshold_days", 14.0),
        ) if config_data else None

        return AnomalyResult(
            repo_path=row["repo_path"],
            analysis_window_days=row["analysis_window_days"],
            total_commits_analyzed=row["total_commits_analyzed"],
            total_anomalies=row["total_anomalies"],
            anomalies_by_author=json.loads(row["anomalies_by_author"]) if row["anomalies_by_author"] else {},
            anomalies_by_type=json.loads(row["anomalies_by_type"]) if row["anomalies_by_type"] else {},
            window_anomalies=[
                TimeWindowAnomaly.from_dict(a)
                for a in json.loads(row["window_anomalies"])
            ] if row["window_anomalies"] else [],
            commit_anomalies=json.loads(row["commit_anomalies"]) if row["commit_anomalies"] else [],
            generated_at=datetime.fromisoformat(row["generated_at"]),
            config=config,
        )

    # Productivity metrics methods
    def add_productivity_metrics(self, metrics: ProductivityMetrics, repo_path: str, config: dict | None = None) -> int:
        """Persist productivity metrics."""
        import json
        with self._conn() as conn:
            cur = conn.execute(
                """
                INSERT INTO productivity_metrics (
                    repo_path, author_email, author_name, analysis_period_days,
                    period_start, period_end, total_commits, total_insertions,
                    total_deletions, active_days, commits_per_active_day,
                    avg_daily_insertions, avg_daily_deletions, time_distribution,
                    work_rhythm, burnout_risk, active_days_list, config, generated_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    repo_path,
                    metrics.author_email,
                    metrics.author_name,
                    metrics.analysis_period_days,
                    metrics.period_start.isoformat(),
                    metrics.period_end.isoformat(),
                    metrics.total_commits,
                    metrics.total_insertions,
                    metrics.total_deletions,
                    metrics.active_days,
                    metrics.commits_per_active_day,
                    metrics.avg_daily_insertions,
                    metrics.avg_daily_deletions,
                    json.dumps(metrics.time_distribution.to_dict()),
                    json.dumps(metrics.work_rhythm.to_dict()),
                    json.dumps(metrics.burnout_risk.to_dict()),
                    json.dumps([d.to_dict() for d in metrics.active_days_list]),
                    json.dumps(config or {}),
                    datetime.now().isoformat(),
                ),
            )
            rowid = cur.lastrowid
            assert rowid is not None
            return rowid

    def get_productivity_metrics(
        self,
        repo_path: str | None = None,
        author_email: str | None = None,
        since: datetime | None = None,
        until: datetime | None = None,
        limit: int | None = None,
    ) -> list[ProductivityMetrics]:
        """Get productivity metrics with optional filters."""
        import json
        query = "SELECT * FROM productivity_metrics WHERE 1=1"
        params: list[Any] = []

        if repo_path:
            query += " AND repo_path = ?"
            params.append(repo_path)
        if author_email:
            query += " AND author_email = ?"
            params.append(author_email)
        if since:
            query += " AND generated_at >= ?"
            params.append(since.isoformat())
        if until:
            query += " AND generated_at <= ?"
            params.append(until.isoformat())

        query += " ORDER BY generated_at DESC"

        if limit:
            query += " LIMIT ?"
            params.append(limit)

        with self._conn() as conn:
            rows = conn.execute(query, params).fetchall()
            return [self._row_to_productivity_metrics(row) for row in rows]

    def get_latest_productivity_metrics(
        self,
        repo_path: str,
        author_email: str | None = None,
    ) -> ProductivityMetrics | None:
        """Get the most recent productivity metrics for a repo/author."""
        import json
        with self._conn() as conn:
            query = "SELECT * FROM productivity_metrics WHERE repo_path = ?"
            params: list[Any] = [repo_path]
            if author_email:
                query += " AND author_email = ?"
                params.append(author_email)
            query += " ORDER BY generated_at DESC LIMIT 1"

            row = conn.execute(query, params).fetchone()
            if row:
                return self._row_to_productivity_metrics(row)
            return None

    def clear_productivity_metrics(self, repo_path: str | None = None, author_email: str | None = None) -> None:
        """Clear productivity metrics, optionally for a specific repo/author."""
        with self._conn() as conn:
            if repo_path and author_email:
                conn.execute(
                    "DELETE FROM productivity_metrics WHERE repo_path = ? AND author_email = ?",
                    (repo_path, author_email),
                )
            elif repo_path:
                conn.execute("DELETE FROM productivity_metrics WHERE repo_path = ?", (repo_path,))
            else:
                conn.execute("DELETE FROM productivity_metrics")

    def _row_to_productivity_metrics(self, row: sqlite3.Row) -> ProductivityMetrics:
        import json
        time_dist = TimeOfDayDistribution.from_dict(json.loads(row["time_distribution"]))
        work_rhythm = WorkRhythm.from_dict(json.loads(row["work_rhythm"]))
        burnout_risk = BurnoutRisk.from_dict(json.loads(row["burnout_risk"]))
        active_days_list = [ActiveDay.from_dict(d) for d in json.loads(row["active_days_list"])]

        return ProductivityMetrics(
            author_email=row["author_email"],
            author_name=row["author_name"],
            analysis_period_days=row["analysis_period_days"],
            period_start=datetime.fromisoformat(row["period_start"]),
            period_end=datetime.fromisoformat(row["period_end"]),
            total_commits=row["total_commits"],
            total_insertions=row["total_insertions"],
            total_deletions=row["total_deletions"],
            active_days=row["active_days"],
            active_days_list=active_days_list,
            commits_per_active_day=row["commits_per_active_day"],
            avg_daily_insertions=row["avg_daily_insertions"],
            avg_daily_deletions=row["avg_daily_deletions"],
            time_distribution=time_dist,
            work_rhythm=work_rhythm,
            burnout_risk=burnout_risk,
        )
