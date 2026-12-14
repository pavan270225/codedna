"""Tests for anomaly_detector module."""

from __future__ import annotations

from datetime import datetime, timedelta
from pathlib import Path
import tempfile

import pytest

from codedna.anomaly_detector import (
    AnomalyConfig,
    AnomalyDetector,
    AnomalyResult,
    CommitPattern,
    TimeWindowAnomaly,
)
from codedna.git_analytics import GitCommit
from codedna.store import Store


class TestAnomalyConfig:
    """Tests for AnomalyConfig dataclass."""

    def test_defaults(self) -> None:
        config = AnomalyConfig()
        assert config.contamination == 0.1
        assert config.n_estimators == 100
        assert config.window_days == 7
        assert config.min_commits == 10
        assert config.late_night_hour == 22
        assert config.burst_threshold == 5.0
        assert config.gap_threshold_days == 14.0

    def test_custom_values(self) -> None:
        config = AnomalyConfig(
            contamination=0.05,
            window_days=14,
            late_night_hour=23,
            burst_threshold=10.0,
            gap_threshold_days=7.0,
        )
        assert config.contamination == 0.05
        assert config.window_days == 14
        assert config.late_night_hour == 23
        assert config.burst_threshold == 10.0
        assert config.gap_threshold_days == 7.0


class TestCommitPattern:
    """Tests for CommitPattern dataclass."""

    def test_from_git_commit(self) -> None:
        commit = GitCommit(
            sha="abc123",
            author_name="Test User",
            author_email="test@example.com",
            author_date=datetime(2024, 1, 15, 23, 30),  # Late night
            committer_name="Test User",
            committer_email="test@example.com",
            committer_date=datetime(2024, 1, 15, 23, 30),
            message="Test commit",
            files_changed=5,
            insertions=100,
            deletions=20,
            file_stats={},
        )

        pattern = CommitPattern.from_git_commit(commit, time_since_last=2.5)

        assert pattern.sha == "abc123"
        assert pattern.author_email == "test@example.com"
        assert pattern.hour_of_day == 23
        assert pattern.is_late_night is True
        assert pattern.files_changed == 5
        assert pattern.insertions == 100
        assert pattern.deletions == 20
        assert pattern.total_changes == 120
        assert pattern.time_since_last_commit_hours == 2.5

    def test_to_feature_vector(self) -> None:
        pattern = CommitPattern(
            sha="abc123",
            author_email="test@example.com",
            author_name="Test User",
            timestamp=datetime(2024, 1, 15, 14, 30),
            hour_of_day=14,
            day_of_week=0,  # Monday
            is_late_night=False,
            files_changed=3,
            insertions=50,
            deletions=10,
            total_changes=60,
            message_length=20,
            is_merge=False,
            time_since_last_commit_hours=1.5,
        )

        vector = pattern.to_feature_vector()
        assert len(vector) == 10
        assert vector[0] == 14.0  # hour_of_day
        assert vector[1] == 0.0   # day_of_week
        assert vector[2] == 3.0   # files_changed
        assert vector[3] == 50.0  # insertions
        assert vector[4] == 10.0  # deletions
        assert vector[5] == 60.0  # total_changes
        assert vector[6] == 20.0  # message_length
        assert vector[7] == 0.0   # is_merge
        assert vector[8] == 0.0   # is_late_night
        assert vector[9] == 1.5   # time_since_last_commit_hours


class TestTimeWindowAnomaly:
    """Tests for TimeWindowAnomaly dataclass."""

    def test_to_from_dict(self) -> None:
        anomaly = TimeWindowAnomaly(
            window_start=datetime(2024, 1, 1),
            window_end=datetime(2024, 1, 8),
            author_email="test@example.com",
            author_name="Test User",
            anomaly_score=0.75,
            is_anomaly=True,
            commit_count=10,
            feature_contributions={"hour_of_day": 0.8, "is_late_night": 0.6},
            flagged_commits=["abc123", "def456"],
        )

        data = anomaly.to_dict()
        assert data["author_email"] == "test@example.com"
        assert data["anomaly_score"] == 0.75
        assert data["is_anomaly"] is True
        assert len(data["flagged_commits"]) == 2

        restored = TimeWindowAnomaly.from_dict(data)
        assert restored.author_email == anomaly.author_email
        assert restored.anomaly_score == anomaly.anomaly_score
        assert restored.is_anomaly == anomaly.is_anomaly
        assert restored.flagged_commits == anomaly.flagged_commits


class TestAnomalyResult:
    """Tests for AnomalyResult dataclass."""

    def test_to_from_dict(self) -> None:
        config = AnomalyConfig(contamination=0.1, window_days=7)
        window_anomaly = TimeWindowAnomaly(
            window_start=datetime(2024, 1, 1),
            window_end=datetime(2024, 1, 8),
            author_email="test@example.com",
            author_name="Test User",
            anomaly_score=0.5,
            is_anomaly=False,
            commit_count=5,
        )

        result = AnomalyResult(
            repo_path="/test/repo",
            analysis_window_days=7,
            total_commits_analyzed=100,
            total_anomalies=5,
            anomalies_by_author={"test@example.com": 3},
            anomalies_by_type={"late_night": 2, "pattern_deviation": 3},
            window_anomalies=[window_anomaly],
            commit_anomalies=[{"sha": "abc123", "anomaly_score": 0.6, "is_anomaly": True}],
            config=config,
        )

        data = result.to_dict()
        assert data["repo_path"] == "/test/repo"
        assert data["total_commits_analyzed"] == 100
        assert data["config"]["contamination"] == 0.1

        restored = AnomalyResult.from_dict(data)
        assert restored.repo_path == result.repo_path
        assert restored.total_commits_analyzed == result.total_commits_analyzed
        assert restored.config is not None
        assert restored.config.contamination == 0.1
        assert len(restored.window_anomalies) == 1


class TestAnomalyDetector:
    """Tests for AnomalyDetector class."""

    def create_sample_commits(self, count: int = 20) -> list[GitCommit]:
        """Create sample commits for testing."""
        commits = []
        base_date = datetime(2024, 1, 1, 12, 0)
        for i in range(count):
            # Most commits during day, some at night
            hour = 14 if i % 5 != 0 else 23
            commit = GitCommit(
                sha=f"sha{i:03d}",
                author_name="Test User",
                author_email="test@example.com",
                author_date=base_date + timedelta(days=i, hours=hour),
                committer_name="Test User",
                committer_email="test@example.com",
                committer_date=base_date + timedelta(days=i, hours=hour),
                message=f"Commit {i}",
                files_changed=3 + (i % 5),
                insertions=50 + i * 10,
                deletions=10 + i * 2,
                file_stats={},
            )
            commits.append(commit)
        return commits

    def test_fit_insufficient_commits(self) -> None:
        config = AnomalyConfig(min_commits=20)
        detector = AnomalyDetector(config)
        commits = self.create_sample_commits(5)  # Less than min_commits

        # Should not raise, just warn
        detector.fit(commits)
        assert not detector._is_fitted

    def test_fit_and_predict(self) -> None:
        config = AnomalyConfig(min_commits=10, contamination=0.2)
        detector = AnomalyDetector(config)
        commits = self.create_sample_commits(30)

        detector.fit(commits)
        assert detector._is_fitted

        results = detector.predict(commits)
        assert len(results) == 30

        # Check result structure
        for r in results:
            assert "sha" in r
            assert "anomaly_score" in r
            assert "is_anomaly" in r
            assert "anomaly_types" in r
            assert "features" in r
            assert 0.0 <= r["anomaly_score"] <= 1.0

    def test_predict_without_fit(self) -> None:
        detector = AnomalyDetector()
        commits = self.create_sample_commits(20)

        # Should auto-fit
        results = detector.predict(commits)
        assert len(results) == 20
        assert detector._is_fitted

    def test_detect_anomalies_empty_repo(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            detector = AnomalyDetector()
            result = detector.detect_anomalies(tmpdir)

            assert result.total_commits_analyzed == 0
            assert result.total_anomalies == 0
            assert result.window_anomalies == []
            assert result.commit_anomalies == []

    def test_detect_anomalies_with_commits(self) -> None:
        # Use the codedna repo itself for testing
        detector = AnomalyDetector(AnomalyConfig(min_commits=5, contamination=0.15))
        result = detector.detect_anomalies(Path("."), since=datetime.now() - timedelta(days=60))

        assert result.total_commits_analyzed > 0
        assert isinstance(result.anomalies_by_author, dict)
        assert isinstance(result.anomalies_by_type, dict)
        assert isinstance(result.window_anomalies, list)
        assert isinstance(result.commit_anomalies, list)

    def test_get_anomaly_summary(self) -> None:
        detector = AnomalyDetector()
        commits = self.create_sample_commits(30)
        result = detector.detect_anomalies(Path("."), since=datetime.now() - timedelta(days=60))

        summary = detector.get_anomaly_summary(result)

        assert "total_commits" in summary
        assert "total_anomalies" in summary
        assert "anomaly_rate_pct" in summary
        assert "top_anomalous_authors" in summary
        assert "anomaly_types" in summary
        assert "anomalous_windows" in summary

    def test_get_anomalies_for_author(self) -> None:
        detector = AnomalyDetector()
        # Use our sample commits with known author_email
        commits = self.create_sample_commits(30)
        result = detector.detect_anomalies(Path("."), since=datetime.now() - timedelta(days=60))

        # Filter commits with author_email
        author_emails = [c.get("author_email") for c in result.commit_anomalies if "author_email" in c]
        if author_emails:
            author = author_emails[0]
            author_data = detector.get_anomalies_for_author(result, author)
            assert "author_email" in author_data
            assert author_data["author_email"] == author
            assert "commit_anomalies" in author_data
            assert "window_anomalies" in author_data
            assert "total_commits" in author_data
            assert "anomalous_commits" in author_data
        else:
            # Test with a known author from our sample commits
            author_data = detector.get_anomalies_for_author(result, "test@example.com")
            assert "author_email" in author_data
            assert author_data["author_email"] == "test@example.com"

    def test_anomaly_types_detection(self) -> None:
        """Test that different anomaly types are detected."""
        # Create commits with specific patterns
        commits = []

        # Late night commit
        commits.append(GitCommit(
            sha="late1",
            author_name="User",
            author_email="user@test.com",
            author_date=datetime(2024, 1, 1, 23, 0),
            committer_name="User",
            committer_email="user@test.com",
            committer_date=datetime(2024, 1, 1, 23, 0),
            message="Late night commit",
            files_changed=5,
            insertions=100,
            deletions=20,
            file_stats={},
        ))

        # Large commit
        commits.append(GitCommit(
            sha="large1",
            author_name="User",
            author_email="user@test.com",
            author_date=datetime(2024, 1, 2, 14, 0),
            committer_name="User",
            committer_email="user@test.com",
            committer_date=datetime(2024, 1, 2, 14, 0),
            message="Large commit",
            files_changed=30,
            insertions=1000,
            deletions=200,
            file_stats={},
        ))

        # Normal commits
        for i in range(10):
            commits.append(GitCommit(
                sha=f"norm{i}",
                author_name="User",
                author_email="user@test.com",
                author_date=datetime(2024, 1, 3 + i, 14, 0),
                committer_name="User",
                committer_email="user@test.com",
                committer_date=datetime(2024, 1, 3 + i, 14, 0),
                message=f"Normal commit {i}",
                files_changed=3,
                insertions=50,
                deletions=10,
                file_stats={},
            ))

        detector = AnomalyDetector(AnomalyConfig(min_commits=5, contamination=0.2))
        result = detector.predict(commits)

        # Check anomaly types
        anomaly_types_found = set()
        for r in result:
            if r["is_anomaly"]:
                anomaly_types_found.update(r["anomaly_types"])

        # Should detect at least some anomaly types
        assert len(anomaly_types_found) > 0


class TestStoreAnomalyIntegration:
    """Tests for Store integration with anomaly results."""

    def test_add_and_get_anomaly_result(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            db_path = Path(tmpdir) / "test.db"
            store = Store(db_path)

            # Create a dummy result
            window_anomaly = TimeWindowAnomaly(
                window_start=datetime(2024, 1, 1),
                window_end=datetime(2024, 1, 8),
                author_email="test@example.com",
                author_name="Test User",
                anomaly_score=0.5,
                is_anomaly=False,
                commit_count=5,
            )

            result = AnomalyResult(
                repo_path="/test/repo",
                analysis_window_days=7,
                total_commits_analyzed=10,
                total_anomalies=1,
                anomalies_by_author={"test@example.com": 1},
                anomalies_by_type={"late_night": 1},
                window_anomalies=[window_anomaly],
                commit_anomalies=[{"sha": "abc", "anomaly_score": 0.6, "is_anomaly": True}],
            )

            # Add result
            store.add_anomaly_result(result)

            # Retrieve
            results = store.get_anomaly_results(repo_path="/test/repo")
            assert len(results) == 1

            retrieved = results[0]
            assert retrieved.repo_path == "/test/repo"
            assert retrieved.total_commits_analyzed == 10
            assert retrieved.total_anomalies == 1
            assert len(retrieved.window_anomalies) == 1
            assert retrieved.window_anomalies[0].author_email == "test@example.com"

    def test_get_latest_anomaly_result(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            db_path = Path(tmpdir) / "test.db"
            store = Store(db_path)

            # Add two results
            for i in range(2):
                result = AnomalyResult(
                    repo_path="/test/repo",
                    analysis_window_days=7,
                    total_commits_analyzed=10 + i,
                    total_anomalies=1,
                    anomalies_by_author={},
                    anomalies_by_type={},
                    window_anomalies=[],
                    commit_anomalies=[],
                    generated_at=datetime(2024, 1, 1 + i),
                )
                store.add_anomaly_result(result)

            latest = store.get_latest_anomaly_result("/test/repo")
            assert latest is not None
            assert latest.total_commits_analyzed == 11  # Second one

    def test_clear_anomaly_results(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            db_path = Path(tmpdir) / "test.db"
            store = Store(db_path)

            result = AnomalyResult(
                repo_path="/test/repo",
                analysis_window_days=7,
                total_commits_analyzed=10,
                total_anomalies=1,
                anomalies_by_author={},
                anomalies_by_type={},
                window_anomalies=[],
                commit_anomalies=[],
            )
            store.add_anomaly_result(result)

            store.clear_anomaly_results(repo_path="/test/repo")
            results = store.get_anomaly_results(repo_path="/test/repo")
            assert len(results) == 0


if __name__ == "__main__":
    pytest.main([__file__, "-v"])