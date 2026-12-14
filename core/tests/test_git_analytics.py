"""Tests for the git analytics module."""

from __future__ import annotations

from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from codedna.git_analytics import (
    GitAnalytics,
    GitCommit,
    GitRepoStats,
    CommitFrequency,
    AuthorActivity,
    CodeChangeStats,
    fetch_git_history_cli,
    get_repo_stats_cli,
)


class TestGitCommit:
    def test_to_dict(self):
        commit = GitCommit(
            sha="abc123",
            author_name="Test Author",
            author_email="test@example.com",
            author_date=datetime(2024, 1, 15, 10, 30),
            committer_name="Test Author",
            committer_email="test@example.com",
            committer_date=datetime(2024, 1, 15, 10, 30),
            message="Test commit",
            files_changed=2,
            insertions=10,
            deletions=5,
            file_stats={"test.py": {"insertions": 10, "deletions": 5}},
        )
        d = commit.to_dict()
        assert d["sha"] == "abc123"
        assert d["author_name"] == "Test Author"
        assert d["files_changed"] == 2
        assert d["file_stats"]["test.py"]["insertions"] == 10

    def test_from_dict(self):
        data = {
            "sha": "abc123",
            "author_name": "Test Author",
            "author_email": "test@example.com",
            "author_date": "2024-01-15T10:30:00",
            "committer_name": "Test Author",
            "committer_email": "test@example.com",
            "committer_date": "2024-01-15T10:30:00",
            "message": "Test commit",
            "files_changed": 2,
            "insertions": 10,
            "deletions": 5,
            "file_stats": {"test.py": {"insertions": 10, "deletions": 5}},
        }
        commit = GitCommit.from_dict(data)
        assert commit.sha == "abc123"
        assert commit.author_name == "Test Author"
        assert commit.author_date == datetime(2024, 1, 15, 10, 30)


class TestCommitFrequency:
    def test_to_dict(self):
        freq = CommitFrequency(
            total_commits=100,
            date_range=(datetime(2024, 1, 1), datetime(2024, 1, 31)),
            commits_per_day=3.23,
            commits_per_week=22.6,
            by_day_of_week={0: 15, 1: 20, 2: 18, 3: 17, 4: 16, 5: 8, 6: 6},
            by_hour_of_day={9: 10, 10: 15, 11: 12, 14: 20, 15: 18, 16: 15},
            streak_days=7,
        )
        d = freq.to_dict()
        assert d["total_commits"] == 100
        assert d["commits_per_day"] == 3.23
        assert d["by_day_of_week"][0] == 15


class TestAuthorActivity:
    def test_to_dict(self):
        author = AuthorActivity(
            author_name="John Doe",
            author_email="john@example.com",
            commit_count=50,
            total_insertions=1000,
            total_deletions=200,
            first_commit=datetime(2024, 1, 1),
            last_commit=datetime(2024, 1, 31),
            files_touched={"file1.py", "file2.py"},
            avg_commit_size=24.0,
        )
        d = author.to_dict()
        assert d["author_name"] == "John Doe"
        assert d["commit_count"] == 50
        assert set(d["files_touched"]) == {"file1.py", "file2.py"}


class TestCodeChangeStats:
    def test_to_dict(self):
        changes = CodeChangeStats(
            total_files_changed=10,
            total_insertions=1000,
            total_deletions=200,
            net_change=800,
            by_extension={"py": {"insertions": 800, "deletions": 150, "files": 8}, "js": {"insertions": 200, "deletions": 50, "files": 2}},
            by_file={"main.py": {"insertions": 500, "deletions": 100, "commits": 5}},
            largest_commits=[{"sha": "abc123", "message": "Big commit", "insertions": 200, "deletions": 50, "total": 250}],
        )
        d = changes.to_dict()
        assert d["total_files_changed"] == 10
        assert d["net_change"] == 800
        assert d["by_extension"]["py"]["insertions"] == 800


class TestGitRepoStats:
    def test_to_dict(self):
        freq = CommitFrequency(
            total_commits=10,
            date_range=(datetime(2024, 1, 1), datetime(2024, 1, 10)),
            commits_per_day=1.0,
            commits_per_week=7.0,
            by_day_of_week={},
            by_hour_of_day={},
            streak_days=3,
        )
        author = AuthorActivity(
            author_name="Test",
            author_email="test@test.com",
            commit_count=10,
            total_insertions=100,
            total_deletions=10,
            first_commit=datetime(2024, 1, 1),
            last_commit=datetime(2024, 1, 10),
        )
        changes = CodeChangeStats(
            total_files_changed=5,
            total_insertions=100,
            total_deletions=10,
            net_change=90,
            by_extension={},
            by_file={},
            largest_commits=[],
        )
        stats = GitRepoStats(
            repo_path="/test/repo",
            commit_count=10,
            author_count=1,
            date_range=(datetime(2024, 1, 1), datetime(2024, 1, 10)),
            frequency=freq,
            authors=[author],
            code_changes=changes,
            branches=["main", "dev"],
            current_branch="main",
            remote_url="https://github.com/test/repo.git",
        )
        d = stats.to_dict()
        assert d["repo_path"] == "/test/repo"
        assert d["commit_count"] == 10
        assert d["branches"] == ["main", "dev"]
        assert d["remote_url"] == "https://github.com/test/repo.git"


class TestGitAnalytics:
    def setup_method(self):
        self.repo_path = Path(".")
        self.analytics = GitAnalytics(self.repo_path)

    def test_init(self):
        assert self.analytics.repo_path == Path(".").resolve()

    @patch("codedna.git_analytics.GITPYTHON_AVAILABLE", True)
    @patch("codedna.git_analytics.git")
    def test_get_repo(self, mock_git):
        mock_repo = MagicMock()
        mock_git.Repo.return_value = mock_repo

        repo = self.analytics._get_repo()
        assert repo == mock_repo
        # Path(".").resolve() becomes the actual cwd
        mock_git.Repo.assert_called_once()

    @patch("codedna.git_analytics.GITPYTHON_AVAILABLE", True)
    @patch("codedna.git_analytics.git")
    def test_get_repo_invalid(self, mock_git):
        mock_git.InvalidGitRepositoryError = Exception
        mock_git.NoSuchPathError = Exception
        mock_git.Repo.side_effect = Exception("Not a git repo")

        repo = self.analytics._get_repo()
        assert repo is None

    @patch("codedna.git_analytics.GITPYTHON_AVAILABLE", False)
    def test_get_repo_no_gitpython(self):
        repo = self.analytics._get_repo()
        assert repo is None

    @patch("codedna.git_analytics.GITPYTHON_AVAILABLE", True)
    @patch("codedna.git_analytics.git")
    def test_fetch_git_history(self, mock_git):
        mock_repo = MagicMock()
        mock_git.Repo.return_value = mock_repo

        # Mock rev_list output
        mock_repo.git.rev_list.return_value = (
            "abc123|John Doe|john@example.com|2024-01-15 10:30:00 +0000|"
            "John Doe|john@example.com|2024-01-15 10:30:00 +0000|Test commit\n"
            "def456|Jane Smith|jane@example.com|2024-01-14 09:00:00 +0000|"
            "Jane Smith|jane@example.com|2024-01-14 09:00:00 +0000|Another commit"
        )

        # Mock commit stats
        mock_commit1 = MagicMock()
        mock_commit1.stats.total = {"files": 2, "insertions": 10, "deletions": 5}
        mock_commit1.stats.files = {"test.py": {"insertions": 10, "deletions": 5}}

        mock_commit2 = MagicMock()
        mock_commit2.stats.total = {"files": 1, "insertions": 5, "deletions": 2}
        mock_commit2.stats.files = {"other.py": {"insertions": 5, "deletions": 2}}

        mock_repo.commit.side_effect = [mock_commit1, mock_commit2]

        commits = self.analytics.fetch_git_history()
        assert len(commits) == 2
        assert commits[0].sha == "abc123"
        assert commits[0].author_name == "John Doe"
        assert commits[1].sha == "def456"
        assert commits[1].author_name == "Jane Smith"

    @patch("codedna.git_analytics.GITPYTHON_AVAILABLE", True)
    @patch("codedna.git_analytics.git")
    def test_fetch_git_history_with_filters(self, mock_git):
        mock_repo = MagicMock()
        mock_git.Repo.return_value = mock_repo
        mock_repo.git.rev_list.return_value = ""

        since = datetime(2024, 1, 1)
        until = datetime(2024, 1, 31)
        author = "John Doe"
        max_count = 10

        commits = self.analytics.fetch_git_history(since=since, until=until, author=author, max_count=max_count)

        # Verify rev_list was called with correct args
        call_args = mock_repo.git.rev_list.call_args[0]
        assert "--since=2024-01-01T00:00:00" in call_args
        assert "--until=2024-01-31T00:00:00" in call_args
        assert "--author=John Doe" in call_args
        assert "--max-count=10" in call_args

    def test_get_commit_frequency_empty(self):
        freq = self.analytics.get_commit_frequency([])
        assert freq.total_commits == 0
        assert freq.commits_per_day == 0.0

    def test_get_commit_frequency(self):
        now = datetime.now()
        commits = [
            GitCommit(
                sha="1", author_name="A", author_email="a@a.com",
                author_date=now - timedelta(days=5),
                committer_name="A", committer_email="a@a.com",
                committer_date=now - timedelta(days=5),
                message="c1", files_changed=1, insertions=10, deletions=0, file_stats={}
            ),
            GitCommit(
                sha="2", author_name="A", author_email="a@a.com",
                author_date=now - timedelta(days=3),
                committer_name="A", committer_email="a@a.com",
                committer_date=now - timedelta(days=3),
                message="c2", files_changed=1, insertions=5, deletions=0, file_stats={}
            ),
            GitCommit(
                sha="3", author_name="B", author_email="b@b.com",
                author_date=now - timedelta(days=1),
                committer_name="B", committer_email="b@b.com",
                committer_date=now - timedelta(days=1),
                message="c3", files_changed=1, insertions=3, deletions=0, file_stats={}
            ),
        ]
        freq = self.analytics.get_commit_frequency(commits)
        assert freq.total_commits == 3
        assert freq.commits_per_day > 0
        assert freq.by_day_of_week  # Should have day-of-week distribution
        assert freq.by_hour_of_day  # Should have hour-of-day distribution

    def test_get_author_stats(self):
        now = datetime.now()
        commits = [
            GitCommit(
                sha="1", author_name="Alice", author_email="alice@test.com",
                author_date=now - timedelta(days=5),
                committer_name="Alice", committer_email="alice@test.com",
                committer_date=now - timedelta(days=5),
                message="c1", files_changed=1, insertions=10, deletions=0,
                file_stats={"file1.py": {"insertions": 10, "deletions": 0}}
            ),
            GitCommit(
                sha="2", author_name="Alice", author_email="alice@test.com",
                author_date=now - timedelta(days=3),
                committer_name="Alice", committer_email="alice@test.com",
                committer_date=now - timedelta(days=3),
                message="c2", files_changed=1, insertions=5, deletions=2,
                file_stats={"file2.py": {"insertions": 5, "deletions": 2}}
            ),
            GitCommit(
                sha="3", author_name="Bob", author_email="bob@test.com",
                author_date=now - timedelta(days=1),
                committer_name="Bob", committer_email="bob@test.com",
                committer_date=now - timedelta(days=1),
                message="c3", files_changed=1, insertions=20, deletions=5,
                file_stats={"file3.py": {"insertions": 20, "deletions": 5}}
            ),
        ]
        authors = self.analytics.get_author_stats(commits)
        assert len(authors) == 2
        assert authors[0].author_name == "Alice"  # More commits
        assert authors[0].commit_count == 2
        assert authors[0].total_insertions == 15
        assert authors[0].total_deletions == 2
        assert authors[1].author_name == "Bob"
        assert authors[1].commit_count == 1

    def test_get_code_changes(self):
        now = datetime.now()
        commits = [
            GitCommit(
                sha="1", author_name="A", author_email="a@a.com",
                author_date=now - timedelta(days=5),
                committer_name="A", committer_email="a@a.com",
                committer_date=now - timedelta(days=5),
                message="c1", files_changed=2, insertions=10, deletions=5,
                file_stats={"file1.py": {"insertions": 5, "deletions": 3}, "file2.js": {"insertions": 5, "deletions": 2}}
            ),
            GitCommit(
                sha="2", author_name="A", author_email="a@a.com",
                author_date=now - timedelta(days=3),
                committer_name="A", committer_email="a@a.com",
                committer_date=now - timedelta(days=3),
                message="c2", files_changed=1, insertions=20, deletions=10,
                file_stats={"file1.py": {"insertions": 20, "deletions": 10}}
            ),
        ]
        changes = self.analytics.get_code_changes(commits)
        assert changes.total_files_changed == 2  # file1.py and file2.js
        assert changes.total_insertions == 30
        assert changes.total_deletions == 15
        assert changes.net_change == 15
        assert "py" in changes.by_extension
        assert "js" in changes.by_extension
        assert changes.by_file["file1.py"]["insertions"] == 25
        assert len(changes.largest_commits) == 2

    @patch("codedna.git_analytics.GITPYTHON_AVAILABLE", True)
    @patch("codedna.git_analytics.git")
    def test_get_repo_stats(self, mock_git):
        mock_repo = MagicMock()
        mock_git.Repo.return_value = mock_repo
        mock_repo.git.rev_list.return_value = ""

        # Mock branches properly
        mock_branch1 = MagicMock()
        mock_branch1.name = "main"
        mock_branch2 = MagicMock()
        mock_branch2.name = "dev"
        mock_repo.branches = [mock_branch1, mock_branch2]

        mock_repo.active_branch.name = "main"

        mock_remote = MagicMock()
        mock_remote.url = "https://github.com/test/repo.git"
        mock_repo.remotes = [mock_remote]

        stats = self.analytics.get_repo_stats()
        assert stats.repo_path == str(Path(".").resolve())
        assert stats.current_branch == "main"
        assert stats.branches == ["main", "dev"]
        assert stats.remote_url == "https://github.com/test/repo.git"

    def test_to_attributions(self):
        now = datetime.now()
        commits = [
            GitCommit(
                sha="abc123", author_name="Alice", author_email="alice@test.com",
                author_date=now,
                committer_name="Alice", committer_email="alice@test.com",
                committer_date=now,
                message="Test commit", files_changed=1, insertions=10, deletions=2,
                file_stats={"test.py": {"insertions": 10, "deletions": 2}}
            ),
        ]
        attrs = self.analytics.to_attributions(commits)
        assert len(attrs) == 1
        assert attrs[0].file == Path("test.py")
        assert attrs[0].source_hint == "git"
        assert attrs[0].metadata["commit_sha"] == "abc123"
        assert attrs[0].metadata["author"] == "Alice <alice@test.com>"


class TestCLIHelpers:
    @patch("codedna.git_analytics.GitAnalytics.fetch_git_history")
    def test_fetch_git_history_cli(self, mock_fetch):
        mock_fetch.return_value = [
            GitCommit(
                sha="abc", author_name="A", author_email="a@a.com",
                author_date=datetime.now(), committer_name="A", committer_email="a@a.com",
                committer_date=datetime.now(), message="test", files_changed=1,
                insertions=10, deletions=0, file_stats={}
            )
        ]
        commits = fetch_git_history_cli(repo=".", since_days=30)
        assert len(commits) == 1
        mock_fetch.assert_called_once()

    @patch("codedna.git_analytics.GitAnalytics.get_repo_stats")
    def test_get_repo_stats_cli(self, mock_stats):
        mock_stats.return_value = GitRepoStats(
            repo_path=".", commit_count=10, author_count=2,
            date_range=(datetime.now(), datetime.now()),
            frequency=CommitFrequency(0, (datetime.now(), datetime.now()), 0, 0, {}, {}, 0),
            authors=[],
            code_changes=CodeChangeStats(0, 0, 0, 0, {}, {}, []),
            branches=["main"], current_branch="main"
        )
        stats = get_repo_stats_cli(repo=".", since_days=30)
        assert stats.commit_count == 10
        mock_stats.assert_called_once()