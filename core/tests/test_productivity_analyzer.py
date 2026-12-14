"""Tests for productivity_analyzer module."""

from __future__ import annotations

from datetime import datetime, timedelta
from pathlib import Path

import pytest

from codedna.models import (
    ActiveDay,
    TimeOfDayDistribution,
    WorkRhythm,
    BurnoutRisk,
    ProductivityMetrics,
)
from codedna.productivity_analyzer import ProductivityAnalyzer, ProductivityConfig
from codedna.git_analytics import GitAnalytics, GitCommit


class TestProductivityConfig:
    """Test ProductivityConfig defaults and customization."""

    def test_default_config(self):
        config = ProductivityConfig()
        assert config.work_hours_start == 9
        assert config.work_hours_end == 17
        assert config.late_night_threshold == 22
        assert config.early_morning_threshold == 6
        assert config.weight_late_night == 0.25
        assert config.weight_weekend == 0.20
        assert config.weight_streak_broken == 0.20
        assert config.weight_velocity_drop == 0.20
        assert config.weight_high_intensity == 0.15
        assert config.risk_low_threshold == 0.3
        assert config.risk_moderate_threshold == 0.5
        assert config.risk_high_threshold == 0.7
        assert config.min_commits == 10
        assert config.min_active_days == 5

    def test_custom_config(self):
        config = ProductivityConfig(
            work_hours_start=10,
            work_hours_end=18,
            late_night_threshold=23,
            weight_late_night=0.3,
        )
        assert config.work_hours_start == 10
        assert config.work_hours_end == 18
        assert config.late_night_threshold == 23
        assert config.weight_late_night == 0.3


class TestActiveDay:
    """Test ActiveDay model."""

    def test_active_day_creation(self):
        day = ActiveDay(
            date=datetime(2024, 1, 15),
            commit_count=5,
            insertions=100,
            deletions=20,
            active_hours=[9, 10, 14, 15],
            is_weekend=False,
        )
        assert day.commit_count == 5
        assert day.insertions == 100
        assert day.deletions == 20
        assert day.active_hours == [9, 10, 14, 15]
        assert day.is_weekend is False

    def test_active_day_to_dict(self):
        day = ActiveDay(
            date=datetime(2024, 1, 15),
            commit_count=5,
            insertions=100,
            deletions=20,
            active_hours=[9, 10],
            is_weekend=False,
        )
        d = day.to_dict()
        assert d["date"] == "2024-01-15T00:00:00"
        assert d["commit_count"] == 5
        assert d["insertions"] == 100
        assert d["deletions"] == 20
        assert d["active_hours"] == [9, 10]
        assert d["is_weekend"] is False

    def test_active_day_from_dict(self):
        data = {
            "date": "2024-01-15T00:00:00",
            "commit_count": 5,
            "insertions": 100,
            "deletions": 20,
            "active_hours": [9, 10],
            "is_weekend": False,
        }
        day = ActiveDay.from_dict(data)
        assert day.date == datetime(2024, 1, 15)
        assert day.commit_count == 5
        assert day.is_weekend is False


class TestTimeOfDayDistribution:
    """Test TimeOfDayDistribution model."""

    def test_time_distribution_creation(self):
        dist = TimeOfDayDistribution(
            by_hour={9: 5, 10: 10, 14: 8},
            total_commits=23,
            peak_hour=10,
            peak_count=10,
            work_hours_pct=65.0,
            late_night_pct=5.0,
        )
        assert dist.total_commits == 23
        assert dist.peak_hour == 10
        assert dist.work_hours_pct == 65.0

    def test_time_distribution_to_from_dict(self):
        dist = TimeOfDayDistribution(
            by_hour={9: 5, 10: 10},
            total_commits=15,
            peak_hour=10,
            peak_count=10,
            work_hours_pct=80.0,
            late_night_pct=0.0,
        )
        d = dist.to_dict()
        restored = TimeOfDayDistribution.from_dict(d)
        assert restored.by_hour == {9: 5, 10: 10}
        assert restored.total_commits == 15
        assert restored.peak_hour == 10


class TestWorkRhythm:
    """Test WorkRhythm model."""

    def test_work_rhythm_creation(self):
        rhythm = WorkRhythm(
            daily_regularity=0.8,
            weekly_regularity=0.7,
            hourly_regularity=0.6,
            current_streak=5,
            longest_streak=10,
            streak_history=[3, 5, 2, 10],
            weekend_commit_ratio=0.1,
            weekday_avg_commits=3.5,
            weekend_avg_commits=0.5,
            work_hours_start=9,
            work_hours_end=17,
            work_hours_adherence=75.0,
        )
        assert rhythm.daily_regularity == 0.8
        assert rhythm.current_streak == 5
        assert rhythm.work_hours_adherence == 75.0

    def test_work_rhythm_to_from_dict(self):
        rhythm = WorkRhythm(
            daily_regularity=0.8,
            weekly_regularity=0.7,
            hourly_regularity=0.6,
            current_streak=5,
            longest_streak=10,
            streak_history=[3, 5],
            weekend_commit_ratio=0.1,
            weekday_avg_commits=3.5,
            weekend_avg_commits=0.5,
        )
        d = rhythm.to_dict()
        restored = WorkRhythm.from_dict(d)
        assert restored.daily_regularity == 0.8
        assert restored.current_streak == 5
        assert restored.streak_history == [3, 5]


class TestBurnoutRisk:
    """Test BurnoutRisk model."""

    def test_burnout_risk_creation(self):
        risk = BurnoutRisk(
            risk_score=0.65,
            risk_level="high",
            factors={"late_night": 0.8, "weekend": 0.3},
            late_night_ratio=0.2,
            weekend_ratio=0.15,
            streak_broken_days=3,
            avg_daily_commits=4.0,
            max_daily_commits=12,
            commit_velocity_change=0.5,
            recommendations=["Reduce late night work"],
        )
        assert risk.risk_score == 0.65
        assert risk.risk_level == "high"
        assert risk.factors["late_night"] == 0.8

    def test_burnout_risk_to_from_dict(self):
        risk = BurnoutRisk(
            risk_score=0.3,
            risk_level="low",
            factors={},
            late_night_ratio=0.05,
            weekend_ratio=0.05,
            streak_broken_days=0,
            avg_daily_commits=2.0,
            max_daily_commits=5,
            commit_velocity_change=1.2,
            recommendations=["Keep it up!"],
        )
        d = risk.to_dict()
        restored = BurnoutRisk.from_dict(d)
        assert restored.risk_score == 0.3
        assert restored.risk_level == "low"
        assert restored.recommendations == ["Keep it up!"]


class TestProductivityMetrics:
    """Test ProductivityMetrics model."""

    def test_productivity_metrics_creation(self):
        metrics = ProductivityMetrics(
            author_email="test@example.com",
            author_name="Test User",
            analysis_period_days=30,
            period_start=datetime(2024, 1, 1),
            period_end=datetime(2024, 1, 30),
            total_commits=50,
            total_insertions=1000,
            total_deletions=200,
            active_days=15,
            active_days_list=[],
            commits_per_active_day=3.33,
            avg_daily_insertions=66.67,
            avg_daily_deletions=13.33,
            time_distribution=TimeOfDayDistribution(
                by_hour={10: 10},
                total_commits=50,
                peak_hour=10,
                peak_count=10,
                work_hours_pct=80.0,
                late_night_pct=5.0,
            ),
            work_rhythm=WorkRhythm(
                daily_regularity=0.7,
                weekly_regularity=0.6,
                hourly_regularity=0.5,
                current_streak=5,
                longest_streak=10,
                streak_history=[5],
                weekend_commit_ratio=0.1,
                weekday_avg_commits=3.0,
                weekend_avg_commits=0.5,
            ),
            burnout_risk=BurnoutRisk(
                risk_score=0.2,
                risk_level="low",
                factors={},
                late_night_ratio=0.05,
                weekend_ratio=0.1,
                streak_broken_days=0,
                avg_daily_commits=3.0,
                max_daily_commits=8,
                commit_velocity_change=1.0,
                recommendations=["Good work!"],
            ),
        )
        assert metrics.author_email == "test@example.com"
        assert metrics.total_commits == 50

    def test_productivity_metrics_to_from_dict(self):
        metrics = ProductivityMetrics(
            author_email="test@example.com",
            author_name="Test User",
            analysis_period_days=30,
            period_start=datetime(2024, 1, 1),
            period_end=datetime(2024, 1, 30),
            total_commits=50,
            total_insertions=1000,
            total_deletions=200,
            active_days=15,
            active_days_list=[],
            commits_per_active_day=3.33,
            avg_daily_insertions=66.67,
            avg_daily_deletions=13.33,
            time_distribution=TimeOfDayDistribution(
                by_hour={10: 10},
                total_commits=50,
                peak_hour=10,
                peak_count=10,
                work_hours_pct=80.0,
                late_night_pct=5.0,
            ),
            work_rhythm=WorkRhythm(
                daily_regularity=0.7,
                weekly_regularity=0.6,
                hourly_regularity=0.5,
                current_streak=5,
                longest_streak=10,
                streak_history=[5],
                weekend_commit_ratio=0.1,
                weekday_avg_commits=3.0,
                weekend_avg_commits=0.5,
            ),
            burnout_risk=BurnoutRisk(
                risk_score=0.2,
                risk_level="low",
                factors={},
                late_night_ratio=0.05,
                weekend_ratio=0.1,
                streak_broken_days=0,
                avg_daily_commits=3.0,
                max_daily_commits=8,
                commit_velocity_change=1.0,
                recommendations=["Good work!"],
            ),
        )
        d = metrics.to_dict()
        restored = ProductivityMetrics.from_dict(d)
        assert restored.author_email == "test@example.com"
        assert restored.total_commits == 50
        assert restored.time_distribution.peak_hour == 10
        assert restored.burnout_risk.risk_level == "low"


class TestProductivityAnalyzer:
    """Test ProductivityAnalyzer core logic."""

    @pytest.fixture
    def sample_commits(self) -> list[GitCommit]:
        """Create sample commits for testing."""
        base = datetime(2024, 1, 15, 10, 0, 0)
        commits = []
        for i in range(20):
            hour = 9 + (i % 8)  # 9-16
            day_offset = i // 2  # ~2 commits per day
            commits.append(GitCommit(
                sha=f"abc{i:03d}",
                author_name="Test User",
                author_email="test@example.com",
                author_date=base + timedelta(days=day_offset, hours=hour % 24),
                committer_name="Test User",
                committer_email="test@example.com",
                committer_date=base + timedelta(days=day_offset, hours=hour % 24),
                message=f"Commit {i}",
                files_changed=1,
                insertions=50 + i * 2,
                deletions=10 + i,
                file_stats={f"file{i}.py": {"insertions": 50 + i * 2, "deletions": 10 + i}},
            ))
        return commits

    def test_build_active_days(self, sample_commits):
        analyzer = ProductivityAnalyzer()
        active_days = analyzer._build_active_days(sample_commits)

        assert len(active_days) > 0
        # Should have ~10 active days (20 commits / 2 per day)
        assert len(active_days) == 10
        for day in active_days:
            assert day.commit_count >= 1
            assert day.insertions > 0
            assert len(day.active_hours) > 0

    def test_compute_time_distribution(self, sample_commits):
        analyzer = ProductivityAnalyzer()
        dist = analyzer._compute_time_distribution(sample_commits)

        assert dist.total_commits == 20
        assert dist.peak_hour is not None
        assert dist.peak_count > 0
        assert 0 <= dist.work_hours_pct <= 100
        assert 0 <= dist.late_night_pct <= 100
        assert sum(dist.by_hour.values()) == 20

    def test_compute_work_rhythm(self, sample_commits):
        analyzer = ProductivityAnalyzer()
        active_days = analyzer._build_active_days(sample_commits)
        rhythm = analyzer._compute_work_rhythm(sample_commits, active_days)

        assert 0 <= rhythm.daily_regularity <= 1
        assert 0 <= rhythm.weekly_regularity <= 1
        assert 0 <= rhythm.hourly_regularity <= 1
        assert rhythm.current_streak >= 0
        assert rhythm.longest_streak >= rhythm.current_streak
        assert 0 <= rhythm.weekend_commit_ratio <= 1
        assert rhythm.weekday_avg_commits >= 0
        assert 0 <= rhythm.work_hours_adherence <= 100

    def test_compute_streaks(self, sample_commits):
        analyzer = ProductivityAnalyzer()
        active_days = analyzer._build_active_days(sample_commits)
        current, longest, history = analyzer._compute_streaks(active_days)

        assert longest > 0
        assert current >= 0
        assert len(history) > 0
        assert max(history) == longest

    def test_compute_regularity(self):
        analyzer = ProductivityAnalyzer()
        # Perfect regularity
        assert analyzer._compute_regularity([5, 5, 5, 5]) == 1.0
        # Some variation
        reg = analyzer._compute_regularity([4, 5, 6, 5])
        assert 0 < reg < 1
        # Zero mean
        assert analyzer._compute_regularity([0, 0, 0]) == 1.0
        # Single value
        assert analyzer._compute_regularity([5]) == 1.0

    def test_compute_velocity_change(self, sample_commits):
        analyzer = ProductivityAnalyzer()
        velocity = analyzer._compute_velocity_change(sample_commits)
        assert velocity > 0

    def test_generate_recommendations(self):
        analyzer = ProductivityAnalyzer()
        factors = {
            "late_night": 0.8,
            "weekend": 0.6,
            "streak_broken": 0.2,
            "velocity_drop": 0.7,
            "high_intensity": 0.5,
        }
        recs = analyzer._generate_recommendations(
            factors, 0.25, 0.3, 10, 0.3
        )
        assert len(recs) > 0
        assert any("late-night" in r.lower() for r in recs)
        assert any("weekend" in r.lower() for r in recs)
        assert any("velocity" in r.lower() for r in recs)

    def test_analyze_full(self, sample_commits, tmp_path):
        """Test full analyze workflow with a mock repo."""
        # This test would need a real git repo, so we'll test the components
        analyzer = ProductivityAnalyzer()
        active_days = analyzer._build_active_days(sample_commits)
        time_dist = analyzer._compute_time_distribution(sample_commits)
        rhythm = analyzer._compute_work_rhythm(sample_commits, active_days)
        risk = analyzer._compute_burnout_risk(sample_commits, active_days, time_dist, rhythm)

        assert isinstance(risk, BurnoutRisk)
        assert 0 <= risk.risk_score <= 1
        assert risk.risk_level in ["low", "moderate", "high", "critical"]
        assert len(risk.recommendations) > 0


class TestProductivityAnalyzerIntegration:
    """Integration tests using actual git repo."""

    def test_get_active_days_method(self, tmp_path):
        """Test get_active_days with a real git repo."""
        # Initialize a git repo
        import subprocess
        subprocess.run(["git", "init"], cwd=tmp_path, capture_output=True)
        subprocess.run(["git", "config", "user.email", "test@example.com"], cwd=tmp_path, capture_output=True)
        subprocess.run(["git", "config", "user.name", "Test User"], cwd=tmp_path, capture_output=True)

        # Create commits over several days
        base_date = datetime(2024, 1, 1)
        for i in range(5):
            date_str = (base_date + timedelta(days=i)).strftime("%Y-%m-%dT10:00:00")
            file_path = tmp_path / f"file{i}.py"
            file_path.write_text(f"# File {i}\nprint('hello')\n")
            subprocess.run(["git", "add", "."], cwd=tmp_path, capture_output=True)
            env = {"GIT_AUTHOR_DATE": date_str, "GIT_COMMITTER_DATE": date_str}
            subprocess.run(["git", "commit", "-m", f"Commit {i}"], cwd=tmp_path, capture_output=True, env={**subprocess.os.environ, **env})

        analyzer = ProductivityAnalyzer()
        active_days = analyzer.get_active_days(tmp_path)

        assert len(active_days) == 5
        for day in active_days:
            assert day.commit_count == 1
            assert day.insertions > 0

    def test_get_work_rhythm_method(self, tmp_path):
        """Test get_work_rhythm with a real git repo."""
        import subprocess
        subprocess.run(["git", "init"], cwd=tmp_path, capture_output=True)
        subprocess.run(["git", "config", "user.email", "test@example.com"], cwd=tmp_path, capture_output=True)
        subprocess.run(["git", "config", "user.name", "Test User"], cwd=tmp_path, capture_output=True)

        base_date = datetime(2024, 1, 1)
        for i in range(5):
            date_str = (base_date + timedelta(days=i)).strftime("%Y-%m-%dT10:00:00")
            file_path = tmp_path / f"file{i}.py"
            file_path.write_text(f"# File {i}\nprint('hello')\n")
            subprocess.run(["git", "add", "."], cwd=tmp_path, capture_output=True)
            env = {"GIT_AUTHOR_DATE": date_str, "GIT_COMMITTER_DATE": date_str}
            subprocess.run(["git", "commit", "-m", f"Commit {i}"], cwd=tmp_path, capture_output=True, env={**subprocess.os.environ, **env})

        analyzer = ProductivityAnalyzer()
        rhythm = analyzer.get_work_rhythm(tmp_path)

        assert rhythm.current_streak >= 0
        assert rhythm.longest_streak >= 0
        assert 0 <= rhythm.weekend_commit_ratio <= 1

    def test_get_burnout_risk_method(self, tmp_path):
        """Test get_burnout_risk with a real git repo."""
        import subprocess
        subprocess.run(["git", "init"], cwd=tmp_path, capture_output=True)
        subprocess.run(["git", "config", "user.email", "test@example.com"], cwd=tmp_path, capture_output=True)
        subprocess.run(["git", "config", "user.name", "Test User"], cwd=tmp_path, capture_output=True)

        base_date = datetime(2024, 1, 1)
        for i in range(10):
            date_str = (base_date + timedelta(days=i)).strftime("%Y-%m-%dT10:00:00")
            file_path = tmp_path / f"file{i}.py"
            file_path.write_text(f"# File {i}\nprint('hello')\n")
            subprocess.run(["git", "add", "."], cwd=tmp_path, capture_output=True)
            env = {"GIT_AUTHOR_DATE": date_str, "GIT_COMMITTER_DATE": date_str}
            subprocess.run(["git", "commit", "-m", f"Commit {i}"], cwd=tmp_path, capture_output=True, env={**subprocess.os.environ, **env})

        analyzer = ProductivityAnalyzer()
        risk = analyzer.get_burnout_risk(tmp_path)

        assert 0 <= risk.risk_score <= 1
        assert risk.risk_level in ["low", "moderate", "high", "critical"]
        assert len(risk.recommendations) > 0


class TestStoreIntegration:
    """Test productivity metrics persistence in Store."""

    def test_add_and_get_productivity_metrics(self, tmp_path):
        """Test storing and retrieving productivity metrics."""
        from codedna.store import Store
        from codedna.models import (
            ProductivityMetrics,
            TimeOfDayDistribution,
            WorkRhythm,
            BurnoutRisk,
            ActiveDay,
        )

        # Use a test database
        db_path = tmp_path / "test.db"
        store = Store(db_path)

        metrics = ProductivityMetrics(
            author_email="test@example.com",
            author_name="Test User",
            analysis_period_days=30,
            period_start=datetime(2024, 1, 1),
            period_end=datetime(2024, 1, 30),
            total_commits=50,
            total_insertions=1000,
            total_deletions=200,
            active_days=15,
            active_days_list=[],
            commits_per_active_day=3.33,
            avg_daily_insertions=66.67,
            avg_daily_deletions=13.33,
            time_distribution=TimeOfDayDistribution(
                by_hour={10: 10},
                total_commits=50,
                peak_hour=10,
                peak_count=10,
                work_hours_pct=80.0,
                late_night_pct=5.0,
            ),
            work_rhythm=WorkRhythm(
                daily_regularity=0.7,
                weekly_regularity=0.6,
                hourly_regularity=0.5,
                current_streak=5,
                longest_streak=10,
                streak_history=[5],
                weekend_commit_ratio=0.1,
                weekday_avg_commits=3.0,
                weekend_avg_commits=0.5,
            ),
            burnout_risk=BurnoutRisk(
                risk_score=0.2,
                risk_level="low",
                factors={},
                late_night_ratio=0.05,
                weekend_ratio=0.1,
                streak_broken_days=0,
                avg_daily_commits=3.0,
                max_daily_commits=8,
                commit_velocity_change=1.0,
                recommendations=["Good work!"],
            ),
        )

        # Add to store
        rowid = store.add_productivity_metrics(metrics, str(tmp_path))
        assert rowid > 0

        # Retrieve
        results = store.get_productivity_metrics(repo_path=str(tmp_path))
        assert len(results) == 1
        assert results[0].author_email == "test@example.com"
        assert results[0].total_commits == 50
        assert results[0].burnout_risk.risk_level == "low"

        # Test latest
        latest = store.get_latest_productivity_metrics(str(tmp_path), "test@example.com")
        assert latest is not None
        assert latest.author_email == "test@example.com"

        # Clear
        store.clear_productivity_metrics(repo_path=str(tmp_path))
        results = store.get_productivity_metrics(repo_path=str(tmp_path))
        assert len(results) == 0


if __name__ == "__main__":
    pytest.main([__file__, "-v"])