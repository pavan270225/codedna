"""Git history collection and analysis via local git and optional GitHub API."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any
import json
import subprocess
import re
from collections import defaultdict

try:
    import git
    GITPYTHON_AVAILABLE = True
except ImportError:
    GITPYTHON_AVAILABLE = False
    git = None  # type: ignore

try:
    import pandas as pd
    PANDAS_AVAILABLE = True
except ImportError:
    PANDAS_AVAILABLE = False
    pd = None  # type: ignore

from .models import Attribution, AttributionLabel


@dataclass(slots=True)
class GitCommit:
    """A single git commit with metadata."""

    sha: str
    author_name: str
    author_email: str
    author_date: datetime
    committer_name: str
    committer_email: str
    committer_date: datetime
    message: str
    files_changed: int
    insertions: int
    deletions: int
    file_stats: dict[str, dict[str, int]] = field(default_factory=dict)  # file -> {insertions, deletions}

    def to_dict(self) -> dict[str, Any]:
        return {
            "sha": self.sha,
            "author_name": self.author_name,
            "author_email": self.author_email,
            "author_date": self.author_date.isoformat(),
            "committer_name": self.committer_name,
            "committer_email": self.committer_email,
            "committer_date": self.committer_date.isoformat(),
            "message": self.message,
            "files_changed": self.files_changed,
            "insertions": self.insertions,
            "deletions": self.deletions,
            "file_stats": self.file_stats,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> GitCommit:
        return cls(
            sha=data["sha"],
            author_name=data["author_name"],
            author_email=data["author_email"],
            author_date=datetime.fromisoformat(data["author_date"]),
            committer_name=data["committer_name"],
            committer_email=data["committer_email"],
            committer_date=datetime.fromisoformat(data["committer_date"]),
            message=data["message"],
            files_changed=data["files_changed"],
            insertions=data["insertions"],
            deletions=data["deletions"],
            file_stats=data.get("file_stats", {}),
        )


@dataclass(slots=True)
class CommitFrequency:
    """Commit frequency statistics."""

    total_commits: int
    date_range: tuple[datetime, datetime]
    commits_per_day: float
    commits_per_week: float
    by_day_of_week: dict[int, int]  # 0=Monday
    by_hour_of_day: dict[int, int]
    streak_days: int  # consecutive days with commits

    def to_dict(self) -> dict[str, Any]:
        return {
            "total_commits": self.total_commits,
            "date_range": [d.isoformat() for d in self.date_range],
            "commits_per_day": self.commits_per_day,
            "commits_per_week": self.commits_per_week,
            "by_day_of_week": self.by_day_of_week,
            "by_hour_of_day": self.by_hour_of_day,
            "streak_days": self.streak_days,
        }


@dataclass(slots=True)
class AuthorActivity:
    """Author activity statistics."""

    author_name: str
    author_email: str
    commit_count: int
    total_insertions: int
    total_deletions: int
    first_commit: datetime
    last_commit: datetime
    files_touched: set[str] = field(default_factory=set)
    avg_commit_size: float = 0.0

    def to_dict(self) -> dict[str, Any]:
        return {
            "author_name": self.author_name,
            "author_email": self.author_email,
            "commit_count": self.commit_count,
            "total_insertions": self.total_insertions,
            "total_deletions": self.total_deletions,
            "first_commit": self.first_commit.isoformat(),
            "last_commit": self.last_commit.isoformat(),
            "files_touched": list(self.files_touched),
            "avg_commit_size": self.avg_commit_size,
        }


@dataclass(slots=True)
class CodeChangeStats:
    """Code change statistics."""

    total_files_changed: int
    total_insertions: int
    total_deletions: int
    net_change: int
    by_extension: dict[str, dict[str, int]]  # ext -> {insertions, deletions, files}
    by_file: dict[str, dict[str, int]]  # file -> {insertions, deletions, commits}
    largest_commits: list[dict[str, Any]]  # top 5 by total lines changed

    def to_dict(self) -> dict[str, Any]:
        return {
            "total_files_changed": self.total_files_changed,
            "total_insertions": self.total_insertions,
            "total_deletions": self.total_deletions,
            "net_change": self.net_change,
            "by_extension": self.by_extension,
            "by_file": self.by_file,
            "largest_commits": self.largest_commits,
        }


@dataclass(slots=True)
class GitRepoStats:
    """Aggregated repository statistics."""

    repo_path: str
    commit_count: int
    author_count: int
    date_range: tuple[datetime, datetime]
    frequency: CommitFrequency
    authors: list[AuthorActivity]
    code_changes: CodeChangeStats
    branches: list[str]
    current_branch: str
    remote_url: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "repo_path": self.repo_path,
            "commit_count": self.commit_count,
            "author_count": self.author_count,
            "date_range": [d.isoformat() for d in self.date_range],
            "frequency": self.frequency.to_dict(),
            "authors": [a.to_dict() for a in self.authors],
            "code_changes": self.code_changes.to_dict(),
            "branches": self.branches,
            "current_branch": self.current_branch,
            "remote_url": self.remote_url,
        }


class GitAnalytics:
    """Git history analyzer using local git (GitPython) and optional GitHub API."""

    def __init__(self, repo_path: Path | str = "."):
        self.repo_path = Path(repo_path).resolve()
        self._repo: git.Repo | None = None

    def _get_repo(self) -> git.Repo | None:
        """Get or create GitPython repo object."""
        if not GITPYTHON_AVAILABLE:
            return None
        if self._repo is None:
            try:
                self._repo = git.Repo(self.repo_path)
            except (git.InvalidGitRepositoryError, git.NoSuchPathError):
                return None
        return self._repo

    def fetch_git_history(
        self,
        since: datetime | None = None,
        until: datetime | None = None,
        author: str | None = None,
        max_count: int | None = None,
    ) -> list[GitCommit]:
        """Fetch commit history from local git repository."""
        repo = self._get_repo()
        if not repo:
            return []

        commits = []
        rev_list_args = ["--all"]

        if since:
            rev_list_args.append(f"--since={since.isoformat()}")
        if until:
            rev_list_args.append(f"--until={until.isoformat()}")
        if author:
            rev_list_args.append(f"--author={author}")
        if max_count:
            rev_list_args.append(f"--max-count={max_count}")

        rev_list_args.append("--pretty=format:%H|%an|%ae|%ad|%cn|%ce|%cd|%s")
        rev_list_args.append("--date=iso")

        try:
            output = repo.git.rev_list(*rev_list_args)
        except git.GitCommandError:
            return []

        for line in output.strip().split("\n"):
            if not line:
                continue
            parts = line.split("|", 7)
            if len(parts) < 8:
                continue

            sha, an, ae, ad, cn, ce, cd, msg = parts
            try:
                commit = repo.commit(sha)
                stats = commit.stats
                file_stats = {}
                for f, s in stats.files.items():
                    file_stats[f] = {"insertions": s["insertions"], "deletions": s["deletions"]}

                commits.append(GitCommit(
                    sha=sha,
                    author_name=an,
                    author_email=ae,
                    author_date=datetime.fromisoformat(ad.replace("Z", "+00:00")),
                    committer_name=cn,
                    committer_email=ce,
                    committer_date=datetime.fromisoformat(cd.replace("Z", "+00:00")),
                    message=msg,
                    files_changed=stats.total["files"],
                    insertions=stats.total["insertions"],
                    deletions=stats.total["deletions"],
                    file_stats=file_stats,
                ))
            except Exception:
                continue

        return commits

    def get_commit_frequency(self, commits: list[GitCommit] | None = None) -> CommitFrequency:
        """Compute commit frequency statistics."""
        if commits is None:
            commits = self.fetch_git_history()

        if not commits:
            now = datetime.now()
            return CommitFrequency(
                total_commits=0,
                date_range=(now, now),
                commits_per_day=0.0,
                commits_per_week=0.0,
                by_day_of_week={},
                by_hour_of_day={},
                streak_days=0,
            )

        dates = [c.author_date for c in commits]
        dates.sort()
        start_date = dates[0]
        end_date = dates[-1]

        total_days = (end_date - start_date).days + 1
        commits_per_day = len(commits) / max(total_days, 1)
        commits_per_week = commits_per_day * 7

        by_day_of_week: dict[int, int] = defaultdict(int)
        by_hour_of_day: dict[int, int] = defaultdict(int)

        for d in dates:
            by_day_of_week[d.weekday()] += 1  # Monday=0
            by_hour_of_day[d.hour] += 1

        # Calculate streak (consecutive days with commits)
        streak_days = 0
        current_streak = 0
        prev_date = None
        for d in dates:
            day = d.date()
            if prev_date is None or (day - prev_date).days == 1:
                current_streak += 1
            else:
                current_streak = 1
            streak_days = max(streak_days, current_streak)
            prev_date = day

        return CommitFrequency(
            total_commits=len(commits),
            date_range=(start_date, end_date),
            commits_per_day=round(commits_per_day, 2),
            commits_per_week=round(commits_per_week, 2),
            by_day_of_week=dict(by_day_of_week),
            by_hour_of_day=dict(by_hour_of_day),
            streak_days=streak_days,
        )

    def get_author_stats(self, commits: list[GitCommit] | None = None) -> list[AuthorActivity]:
        """Compute per-author statistics."""
        if commits is None:
            commits = self.fetch_git_history()

        author_map: dict[str, AuthorActivity] = {}

        for c in commits:
            key = f"{c.author_name} <{c.author_email}>"
            if key not in author_map:
                author_map[key] = AuthorActivity(
                    author_name=c.author_name,
                    author_email=c.author_email,
                    commit_count=0,
                    total_insertions=0,
                    total_deletions=0,
                    first_commit=c.author_date,
                    last_commit=c.author_date,
                )
            a = author_map[key]
            a.commit_count += 1
            a.total_insertions += c.insertions
            a.total_deletions += c.deletions
            a.first_commit = min(a.first_commit, c.author_date)
            a.last_commit = max(a.last_commit, c.author_date)
            a.files_touched.update(c.file_stats.keys())

        for a in author_map.values():
            a.avg_commit_size = (a.total_insertions + a.total_deletions) / max(a.commit_count, 1)

        return sorted(author_map.values(), key=lambda x: x.commit_count, reverse=True)

    def get_code_changes(self, commits: list[GitCommit] | None = None) -> CodeChangeStats:
        """Compute code change statistics."""
        if commits is None:
            commits = self.fetch_git_history()

        total_insertions = sum(c.insertions for c in commits)
        total_deletions = sum(c.deletions for c in commits)
        all_files = set()
        by_extension: dict[str, dict[str, int]] = defaultdict(lambda: {"insertions": 0, "deletions": 0, "files": 0})
        by_file: dict[str, dict[str, int]] = defaultdict(lambda: {"insertions": 0, "deletions": 0, "commits": 0})

        for c in commits:
            for f, stats in c.file_stats.items():
                all_files.add(f)
                ext = Path(f).suffix.lower().lstrip(".") or "no-ext"
                by_extension[ext]["insertions"] += stats["insertions"]
                by_extension[ext]["deletions"] += stats["deletions"]
                by_extension[ext]["files"] += 1

                by_file[f]["insertions"] += stats["insertions"]
                by_file[f]["deletions"] += stats["deletions"]
                by_file[f]["commits"] += 1

        # Top 5 largest commits by total lines changed
        largest = sorted(
            [{"sha": c.sha[:8], "message": c.message[:80], "insertions": c.insertions, "deletions": c.deletions, "total": c.insertions + c.deletions} for c in commits],
            key=lambda x: x["total"],
            reverse=True,
        )[:5]

        return CodeChangeStats(
            total_files_changed=len(all_files),
            total_insertions=total_insertions,
            total_deletions=total_deletions,
            net_change=total_insertions - total_deletions,
            by_extension=dict(by_extension),
            by_file=dict(by_file),
            largest_commits=largest,
        )

    def get_repo_stats(
        self,
        since: datetime | None = None,
        until: datetime | None = None,
        author: str | None = None,
    ) -> GitRepoStats:
        """Get complete repository statistics."""
        commits = self.fetch_git_history(since=since, until=until, author=author)
        repo = self._get_repo()

        branches = []
        current_branch = ""
        remote_url = None

        if repo:
            try:
                branches = [b.name for b in repo.branches]
                current_branch = repo.active_branch.name
                if repo.remotes:
                    remote_url = repo.remotes[0].url
            except Exception:
                pass

        return GitRepoStats(
            repo_path=str(self.repo_path),
            commit_count=len(commits),
            author_count=len({f"{c.author_name} <{c.author_email}>" for c in commits}),
            date_range=(
                min(c.author_date for c in commits) if commits else datetime.now(),
                max(c.author_date for c in commits) if commits else datetime.now(),
            ),
            frequency=self.get_commit_frequency(commits),
            authors=self.get_author_stats(commits),
            code_changes=self.get_code_changes(commits),
            branches=branches,
            current_branch=current_branch,
            remote_url=remote_url,
        )

    def to_attributions(self, commits: list[GitCommit]) -> list[Attribution]:
        """Convert GitCommits to Attributions for storage."""
        attributions = []
        for c in commits:
            # Create an attribution per file changed in the commit
            for file_path, stats in c.file_stats.items():
                attr = Attribution(
                    file=Path(file_path),
                    start_line=1,  # Commit-level, not line-specific
                    end_line=stats["insertions"] + stats["deletions"],
                    label=AttributionLabel.HUMAN,  # Default, could be enhanced with AI detection
                    confidence=0.7,
                    timestamp=c.author_date,
                    source_hint="git",
                    metadata={
                        "commit_sha": c.sha,
                        "commit_message": c.message[:100],
                        "insertions": stats["insertions"],
                        "deletions": stats["deletions"],
                        "author": f"{c.author_name} <{c.author_email}>",
                    },
                )
                attributions.append(attr)
        return attributions


def fetch_git_history_cli(
    repo: str = ".",
    since_days: int = 30,
    author: str | None = None,
    max_count: int | None = None,
) -> list[GitCommit]:
    """CLI helper to fetch git history."""
    since = datetime.now() - timedelta(days=since_days)
    analytics = GitAnalytics(repo)
    return analytics.fetch_git_history(since=since, author=author, max_count=max_count)


def get_repo_stats_cli(
    repo: str = ".",
    since_days: int = 30,
    author: str | None = None,
) -> GitRepoStats:
    """CLI helper to get repo stats."""
    since = datetime.now() - timedelta(days=since_days)
    analytics = GitAnalytics(repo)
    return analytics.get_repo_stats(since=since, author=author)