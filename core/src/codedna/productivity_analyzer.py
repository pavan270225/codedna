"""Productivity and burnout analysis from git commit history."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any
from collections import defaultdict
import math
import statistics

from .models import (
    ActiveDay,
    TimeOfDayDistribution,
    WorkRhythm,
    BurnoutRisk,
    ProductivityMetrics,
)
from .git_analytics import GitAnalytics, GitCommit


@dataclass(slots=True)
class ProductivityConfig:
    """Configuration for productivity analysis."""

    # Work hours (default 9am-5pm)
    work_hours_start: int = 9
    work_hours_end: int = 17

    # Burnout thresholds
    late_night_threshold: int = 22  # After this hour is "late night"
    early_morning_threshold: int = 6  # Before this hour is "early morning"

    # Risk scoring weights
    weight_late_night: float = 0.25
    weight_weekend: float = 0.20
    weight_streak_broken: float = 0.20
    weight_velocity_drop: float = 0.20
    weight_high_intensity: float = 0.15

    # Risk level thresholds
    risk_low_threshold: float = 0.3
    risk_moderate_threshold: float = 0.5
    risk_high_threshold: float = 0.7

    # Minimum data requirements
    min_commits: int = 10
    min_active_days: int = 5


class ProductivityAnalyzer:
    """Analyze developer productivity patterns and burnout risk from git history."""

    def __init__(self, config: ProductivityConfig | None = None):
        self.config = config or ProductivityConfig()
        self.git_analytics = GitAnalytics()

    def analyze(
        self,
        repo_path: Path | str,
        author_email: str | None = None,
        since: datetime | None = None,
        until: datetime | None = None,
        work_hours_start: int | None = None,
        work_hours_end: int | None = None,
    ) -> ProductivityMetrics:
        """Analyze productivity metrics for a repository/author."""
        repo_path = Path(repo_path)
        self.git_analytics = GitAnalytics(repo_path)

        # Override work hours if provided
        if work_hours_start is not None:
            self.config.work_hours_start = work_hours_start
        if work_hours_end is not None:
            self.config.work_hours_end = work_hours_end

        # Fetch commits
        commits = self.git_analytics.fetch_git_history(
            since=since, until=until, author=author_email
        )

        if not commits:
            raise ValueError("No commits found for the given criteria")

        # Filter by author if specified
        if author_email:
            commits = [c for c in commits if c.author_email == author_email]

        if not commits:
            raise ValueError(f"No commits found for author: {author_email}")

        # Get author info from first commit
        author_name = commits[0].author_name

        # Determine period
        dates = [c.author_date for c in commits]
        period_start = min(dates)
        period_end = max(dates)
        analysis_period_days = (period_end - period_start).days + 1

        # Build active days
        active_days_list = self._build_active_days(commits)

        # Compute time distribution
        time_distribution = self._compute_time_distribution(commits)

        # Compute work rhythm
        work_rhythm = self._compute_work_rhythm(commits, active_days_list)

        # Compute burnout risk
        burnout_risk = self._compute_burnout_risk(
            commits, active_days_list, time_distribution, work_rhythm
        )

        # Aggregate metrics
        total_commits = len(commits)
        total_insertions = sum(c.insertions for c in commits)
        total_deletions = sum(c.deletions for c in commits)
        active_days = len(active_days_list)

        commits_per_active_day = (
            total_commits / active_days if active_days > 0 else 0
        )
        avg_daily_insertions = (
            total_insertions / active_days if active_days > 0 else 0
        )
        avg_daily_deletions = (
            total_deletions / active_days if active_days > 0 else 0
        )

        return ProductivityMetrics(
            author_email=author_email or commits[0].author_email,
            author_name=author_name,
            analysis_period_days=analysis_period_days,
            period_start=period_start,
            period_end=period_end,
            total_commits=total_commits,
            total_insertions=total_insertions,
            total_deletions=total_deletions,
            active_days=active_days,
            active_days_list=active_days_list,
            commits_per_active_day=round(commits_per_active_day, 2),
            avg_daily_insertions=round(avg_daily_insertions, 2),
            avg_daily_deletions=round(avg_daily_deletions, 2),
            time_distribution=time_distribution,
            work_rhythm=work_rhythm,
            burnout_risk=burnout_risk,
        )

    def _build_active_days(self, commits: list[GitCommit]) -> list[ActiveDay]:
        """Build list of active days with commit details."""
        day_map: dict[str, list[GitCommit]] = defaultdict(list)

        for c in commits:
            day_key = c.author_date.date().isoformat()
            day_map[day_key].append(c)

        active_days = []
        for day_str, day_commits in sorted(day_map.items()):
            date = datetime.fromisoformat(day_str)
            is_weekend = date.weekday() >= 5  # Saturday=5, Sunday=6

            insertions = sum(c.insertions for c in day_commits)
            deletions = sum(c.deletions for c in day_commits)

            # Collect unique hours with activity
            active_hours = sorted({c.author_date.hour for c in day_commits})

            active_days.append(ActiveDay(
                date=date,
                commit_count=len(day_commits),
                insertions=insertions,
                deletions=deletions,
                active_hours=active_hours,
                is_weekend=is_weekend,
            ))

        return active_days

    def _compute_time_distribution(self, commits: list[GitCommit]) -> TimeOfDayDistribution:
        """Compute commit distribution by hour of day."""
        by_hour: dict[int, int] = defaultdict(int)

        for c in commits:
            by_hour[c.author_date.hour] += 1

        total_commits = len(commits)
        peak_hour = max(by_hour, key=by_hour.get) if by_hour else None
        peak_count = by_hour[peak_hour] if peak_hour is not None else 0

        # Work hours percentage
        work_hours_commits = sum(
            count for hour, count in by_hour.items()
            if self.config.work_hours_start <= hour < self.config.work_hours_end
        )
        work_hours_pct = (
            work_hours_commits / total_commits * 100 if total_commits > 0 else 0
        )

        # Late night percentage (after 22:00 or before 6:00)
        late_night_commits = sum(
            count for hour, count in by_hour.items()
            if hour >= self.config.late_night_threshold
            or hour < self.config.early_morning_threshold
        )
        late_night_pct = (
            late_night_commits / total_commits * 100 if total_commits > 0 else 0
        )

        return TimeOfDayDistribution(
            by_hour=dict(sorted(by_hour.items())),
            total_commits=total_commits,
            peak_hour=peak_hour,
            peak_count=peak_count,
            work_hours_pct=round(work_hours_pct, 2),
            late_night_pct=round(late_night_pct, 2),
        )

    def _compute_work_rhythm(
        self,
        commits: list[GitCommit],
        active_days: list[ActiveDay],
    ) -> WorkRhythm:
        """Compute work rhythm regularity metrics."""
        if not active_days:
            return WorkRhythm(
                daily_regularity=0.0,
                weekly_regularity=0.0,
                hourly_regularity=0.0,
                current_streak=0,
                longest_streak=0,
                streak_history=[],
                weekend_commit_ratio=0.0,
                weekday_avg_commits=0.0,
                weekend_avg_commits=0.0,
                work_hours_start=self.config.work_hours_start,
                work_hours_end=self.config.work_hours_end,
                work_hours_adherence=0.0,
            )

        # Daily regularity: inverse of coefficient of variation of daily commit counts
        daily_counts = [d.commit_count for d in active_days]
        daily_regularity = self._compute_regularity(daily_counts)

        # Weekly regularity: consistency of commits per weekday
        weekday_counts: dict[int, list[int]] = defaultdict(list)
        for d in active_days:
            weekday_counts[d.date.weekday()].append(d.commit_count)

        weekly_regularity = 0.0
        if weekday_counts:
            # Average regularity across weekdays that have data
            weekday_regularities = []
            for counts in weekday_counts.values():
                if len(counts) > 1:
                    weekday_regularities.append(self._compute_regularity(counts))
            weekly_regularity = (
                statistics.mean(weekday_regularities) if weekday_regularities else 0.0
            )

        # Hourly regularity: consistency of active hours
        all_hours = []
        for d in active_days:
            all_hours.extend(d.active_hours)
        hourly_regularity = self._compute_regularity(all_hours) if all_hours else 0.0

        # Streak calculation
        current_streak, longest_streak, streak_history = self._compute_streaks(active_days)

        # Weekend vs weekday
        weekend_days = [d for d in active_days if d.is_weekend]
        weekday_days = [d for d in active_days if not d.is_weekend]

        weekend_commits = sum(d.commit_count for d in weekend_days)
        weekday_commits = sum(d.commit_count for d in weekday_days)
        total_commits = weekend_commits + weekday_commits

        weekend_commit_ratio = (
            weekend_commits / total_commits if total_commits > 0 else 0.0
        )
        weekday_avg_commits = (
            weekday_commits / len(weekday_days) if weekday_days else 0.0
        )
        weekend_avg_commits = (
            weekend_commits / len(weekend_days) if weekend_days else 0.0
        )

        # Work hours adherence
        work_hours_adherence = self._compute_work_hours_adherence(commits)

        return WorkRhythm(
            daily_regularity=round(daily_regularity, 3),
            weekly_regularity=round(weekly_regularity, 3),
            hourly_regularity=round(hourly_regularity, 3),
            current_streak=current_streak,
            longest_streak=longest_streak,
            streak_history=streak_history,
            weekend_commit_ratio=round(weekend_commit_ratio, 3),
            weekday_avg_commits=round(weekday_avg_commits, 2),
            weekend_avg_commits=round(weekend_avg_commits, 2),
            work_hours_start=self.config.work_hours_start,
            work_hours_end=self.config.work_hours_end,
            work_hours_adherence=round(work_hours_adherence, 2),
        )

    def _compute_regularity(self, values: list[float | int]) -> float:
        """Compute regularity as 1 - coefficient of variation (0-1, higher = more regular)."""
        if len(values) < 2:
            return 1.0

        mean_val = statistics.mean(values)
        if mean_val == 0:
            return 1.0

        stdev = statistics.stdev(values)
        cv = stdev / mean_val
        # Convert to 0-1 scale (lower CV = higher regularity)
        # Using exponential decay to map CV to [0, 1]
        return max(0.0, 1.0 - min(1.0, cv))

    def _compute_streaks(self, active_days: list[ActiveDay]) -> tuple[int, int, list[int]]:
        """Compute streak metrics from active days."""
        if not active_days:
            return 0, 0, []

        # Sort by date
        sorted_days = sorted(active_days, key=lambda d: d.date)

        streaks = []
        current_streak = 1

        for i in range(1, len(sorted_days)):
            prev_date = sorted_days[i - 1].date
            curr_date = sorted_days[i].date
            # Handle both date and datetime
            if isinstance(prev_date, datetime):
                prev_date = prev_date.date()
            if isinstance(curr_date, datetime):
                curr_date = curr_date.date()
            diff = (curr_date - prev_date).days

            if diff == 1:
                current_streak += 1
            else:
                streaks.append(current_streak)
                current_streak = 1

        streaks.append(current_streak)
        longest_streak = max(streaks) if streaks else 0

        # Current streak: check if today or yesterday was active
        now = datetime.now().date()
        last_active = sorted_days[-1].date
        if isinstance(last_active, datetime):
            last_active = last_active.date()
        days_since_last = (now - last_active).days

        if days_since_last <= 1:
            current_streak_val = current_streak
        else:
            current_streak_val = 0

        return current_streak_val, longest_streak, streaks

    def _compute_work_hours_adherence(self, commits: list[GitCommit]) -> float:
        """Compute percentage of commits within work hours."""
        if not commits:
            return 0.0

        work_hours_commits = sum(
            1 for c in commits
            if self.config.work_hours_start <= c.author_date.hour < self.config.work_hours_end
        )
        return work_hours_commits / len(commits) * 100

    def _compute_burnout_risk(
        self,
        commits: list[GitCommit],
        active_days: list[ActiveDay],
        time_distribution: TimeOfDayDistribution,
        work_rhythm: WorkRhythm,
    ) -> BurnoutRisk:
        """Compute burnout risk assessment."""
        if not commits or not active_days:
            return BurnoutRisk(
                risk_score=0.0,
                risk_level="low",
                factors={},
                late_night_ratio=0.0,
                weekend_ratio=0.0,
                streak_broken_days=0,
                avg_daily_commits=0.0,
                max_daily_commits=0,
                commit_velocity_change=1.0,
                recommendations=["Insufficient data for burnout assessment"],
            )

        # Factor 1: Late night commits
        late_night_ratio = time_distribution.late_night_pct / 100.0
        factor_late_night = min(1.0, late_night_ratio * 4)  # 25% late night = max risk

        # Factor 2: Weekend work
        weekend_ratio = work_rhythm.weekend_commit_ratio
        factor_weekend = min(1.0, weekend_ratio * 2.5)  # 40% weekend = max risk

        # Factor 3: Streak broken (days since last commit)
        now = datetime.now().date()
        last_active = max(d.date for d in active_days).date()
        streak_broken_days = (now - last_active).days
        factor_streak_broken = min(1.0, streak_broken_days / 14.0)  # 2 weeks = max risk

        # Factor 4: Velocity drop (recent vs earlier period)
        commit_velocity_change = self._compute_velocity_change(commits)
        factor_velocity_drop = max(0.0, 1.0 - commit_velocity_change)  # Drop = risk

        # Factor 5: High intensity (max daily commits)
        max_daily_commits = max(d.commit_count for d in active_days)
        avg_daily_commits = statistics.mean(d.commit_count for d in active_days)
        factor_high_intensity = min(1.0, max_daily_commits / max(avg_daily_commits * 3, 10))

        # Weighted risk score
        weights = {
            "late_night": self.config.weight_late_night,
            "weekend": self.config.weight_weekend,
            "streak_broken": self.config.weight_streak_broken,
            "velocity_drop": self.config.weight_velocity_drop,
            "high_intensity": self.config.weight_high_intensity,
        }

        factors = {
            "late_night": round(factor_late_night, 3),
            "weekend": round(factor_weekend, 3),
            "streak_broken": round(factor_streak_broken, 3),
            "velocity_drop": round(factor_velocity_drop, 3),
            "high_intensity": round(factor_high_intensity, 3),
        }

        risk_score = sum(
            factors[name] * weight for name, weight in weights.items()
        )
        risk_score = round(min(1.0, max(0.0, risk_score)), 3)

        # Risk level
        if risk_score >= self.config.risk_high_threshold:
            risk_level = "critical"
        elif risk_score >= self.config.risk_moderate_threshold:
            risk_level = "high"
        elif risk_score >= self.config.risk_low_threshold:
            risk_level = "moderate"
        else:
            risk_level = "low"

        # Generate recommendations
        recommendations = self._generate_recommendations(
            factors, late_night_ratio, weekend_ratio, streak_broken_days, commit_velocity_change
        )

        return BurnoutRisk(
            risk_score=risk_score,
            risk_level=risk_level,
            factors=factors,
            late_night_ratio=round(late_night_ratio, 3),
            weekend_ratio=round(weekend_ratio, 3),
            streak_broken_days=streak_broken_days,
            avg_daily_commits=round(avg_daily_commits, 2),
            max_daily_commits=max_daily_commits,
            commit_velocity_change=round(commit_velocity_change, 3),
            recommendations=recommendations,
        )

    def _compute_velocity_change(self, commits: list[GitCommit]) -> float:
        """Compute ratio of recent commit velocity to earlier velocity."""
        if len(commits) < self.config.min_commits:
            return 1.0

        # Sort by date
        sorted_commits = sorted(commits, key=lambda c: c.author_date)

        # Split into two halves
        mid = len(sorted_commits) // 2
        earlier = sorted_commits[:mid]
        recent = sorted_commits[mid:]

        # Get date ranges
        earlier_days = (earlier[-1].author_date - earlier[0].author_date).days + 1
        recent_days = (recent[-1].author_date - recent[0].author_date).days + 1

        earlier_velocity = len(earlier) / max(earlier_days, 1)
        recent_velocity = len(recent) / max(recent_days, 1)

        if earlier_velocity == 0:
            return 1.0

        return recent_velocity / earlier_velocity

    def _generate_recommendations(
        self,
        factors: dict[str, float],
        late_night_ratio: float,
        weekend_ratio: float,
        streak_broken_days: int,
        velocity_change: float,
    ) -> list[str]:
        """Generate actionable recommendations based on risk factors."""
        recommendations = []

        if factors.get("late_night", 0) > 0.5:
            recommendations.append(
                "Reduce late-night commits. Consider setting a cutoff time (e.g., 10 PM)."
            )

        if factors.get("weekend", 0) > 0.4:
            recommendations.append(
                "Limit weekend work. Try to keep weekends commit-free for recovery."
            )

        if factors.get("streak_broken", 0) > 0.5:
            if streak_broken_days > 7:
                recommendations.append(
                    f"Extended break detected ({streak_broken_days} days). "
                    "Consider a gradual return to avoid overwhelm."
                )
            else:
                recommendations.append(
                    "Commit streak broken. Try to maintain daily momentum, "
                    "even with small commits."
                )

        if factors.get("velocity_drop", 0) > 0.5:
            recommendations.append(
                "Significant velocity drop detected. Review workload and "
                "consider breaking tasks into smaller chunks."
            )

        if factors.get("high_intensity", 0) > 0.5:
            recommendations.append(
                "High-intensity days detected. Distribute work more evenly "
                "to avoid burnout cycles."
            )

        if not recommendations:
            recommendations.append("Work patterns look healthy. Keep it up!")

        return recommendations

    def get_active_days(
        self,
        repo_path: Path | str,
        author_email: str | None = None,
        since: datetime | None = None,
        until: datetime | None = None,
    ) -> list[ActiveDay]:
        """Get active days for a repository/author."""
        repo_path = Path(repo_path)
        self.git_analytics = GitAnalytics(repo_path)

        commits = self.git_analytics.fetch_git_history(
            since=since, until=until, author=author_email
        )

        if author_email:
            commits = [c for c in commits if c.author_email == author_email]

        return self._build_active_days(commits)

    def get_work_rhythm(
        self,
        repo_path: Path | str,
        author_email: str | None = None,
        since: datetime | None = None,
        until: datetime | None = None,
    ) -> WorkRhythm:
        """Get work rhythm metrics."""
        repo_path = Path(repo_path)
        self.git_analytics = GitAnalytics(repo_path)

        commits = self.git_analytics.fetch_git_history(
            since=since, until=until, author=author_email
        )

        if author_email:
            commits = [c for c in commits if c.author_email == author_email]

        active_days = self._build_active_days(commits)
        return self._compute_work_rhythm(commits, active_days)

    def get_burnout_risk(
        self,
        repo_path: Path | str,
        author_email: str | None = None,
        since: datetime | None = None,
        until: datetime | None = None,
    ) -> BurnoutRisk:
        """Get burnout risk assessment."""
        repo_path = Path(repo_path)
        self.git_analytics = GitAnalytics(repo_path)

        commits = self.git_analytics.fetch_git_history(
            since=since, until=until, author=author_email
        )

        if author_email:
            commits = [c for c in commits if c.author_email == author_email]

        active_days = self._build_active_days(commits)
        time_distribution = self._compute_time_distribution(commits)
        work_rhythm = self._compute_work_rhythm(commits, active_days)

        return self._compute_burnout_risk(commits, active_days, time_distribution, work_rhythm)