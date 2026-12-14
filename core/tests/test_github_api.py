"""Tests for GitHub API integration module (comprehensive coverage)."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

import pytest

from codedna.github_integration import (
    GitHubAuth,
    GitHubAuthType,
    GitHubRateLimit,
    GitHubRepo,
    GitHubCommit,
    GitHubPR,
    GitHubIssue,
    GitHubReview,
    CollectionJob,
    CollectionStatus,
)


class TestGitHubAuth:
    """Tests for GitHubAuth."""

    def test_auth_defaults(self) -> None:
        auth = GitHubAuth()
        assert auth.auth_type == GitHubAuthType.PAT
        assert auth.token is None
        assert auth.token_env == "GITHUB_TOKEN"
        assert auth.is_configured() is False

    def test_auth_with_token(self) -> None:
        auth = GitHubAuth(token="ghp_test123")
        assert auth.resolve_token() == "ghp_test123"
        assert auth.is_configured() is True


class TestGitHubRateLimit:
    """Tests for GitHubRateLimit."""

    def test_rate_limit_properties(self) -> None:
        now = datetime.now()
        rl = GitHubRateLimit(
            limit=5000,
            remaining=4999,
            reset_at=now,
            used=1,
            resource="core",
        )
        assert rl.limit == 5000
        assert rl.remaining == 4999
        assert rl.is_exhausted is False
        assert rl.to_dict()["limit"] == 5000

    def test_from_headers(self) -> None:
        headers = {
            "x-ratelimit-limit": "5000",
            "x-ratelimit-remaining": "4500",
            "x-ratelimit-reset": "1700000000",
            "x-ratelimit-used": "500",
        }
        rl = GitHubRateLimit.from_headers(headers)
        assert rl is not None
        assert rl.limit == 5000
        assert rl.remaining == 4500
        assert rl.used == 500

    def test_exhausted(self) -> None:
        now = datetime.now()
        rl = GitHubRateLimit(
            limit=5000,
            remaining=0,
            reset_at=now,
            used=5000,
            resource="core",
        )
        assert rl.is_exhausted is True


class TestGitHubModels:
    """Tests for GitHub model classes."""

    def test_github_repo_model(self) -> None:
        data = {
            "owner": {"login": "testowner"},
            "name": "testrepo",
            "full_name": "testowner/testrepo",
            "description": "A test repo",
            "private": False,
            "default_branch": "main",
            "stargazers_count": 10,
            "forks_count": 2,
            "open_issues_count": 1,
            "created_at": "2024-01-01T00:00:00Z",
            "updated_at": "2024-01-02T00:00:00Z",
            "pushed_at": "2024-01-02T12:00:00Z",
        }
        repo = GitHubRepo.from_api(data)
        assert repo.owner == "testowner"
        assert repo.name == "testrepo"
        assert repo.repo_id == "testowner/testrepo"
        assert repo.stars == 10
        assert repo.to_dict()["name"] == "testrepo"

    def test_github_commit_model(self) -> None:
        data = {
            "sha": "abcdef123456",
            "commit": {
                "message": "fix: bug",
                "author": {"name": "Author", "email": "author@example.com", "date": "2024-01-01T10:00:00Z"},
                "committer": {"name": "Committer", "email": "committer@example.com", "date": "2024-01-01T10:00:00Z"},
            },
            "url": "https://api.github.com/commits/abcdef",
            "html_url": "https://github.com/test/commit/abcdef",
            "parents": [{"sha": "123456"}],
            "stats": {"additions": 5, "deletions": 2, "total": 7},
        }
        commit = GitHubCommit.from_api(data)
        assert commit.sha == "abcdef123456"
        assert commit.message == "fix: bug"
        assert commit.author_name == "Author"
        assert commit.stats["additions"] == 5
        assert commit.to_dict()["sha"] == "abcdef123456"

    def test_github_pr_model(self) -> None:
        data = {
            "number": 42,
            "title": "Feature PR",
            "state": "open",
            "user": {"login": "dev1", "id": 123},
            "created_at": "2024-01-01T00:00:00Z",
            "updated_at": "2024-01-01T01:00:00Z",
            "base": {"ref": "main", "repo": {"full_name": "owner/repo"}},
            "head": {"ref": "feature", "repo": {"full_name": "owner/repo"}},
            "additions": 100,
            "deletions": 10,
            "changed_files": 3,
            "draft": False,
            "merged": False,
        }
        pr = GitHubPR.from_api(data)
        assert pr.number == 42
        assert pr.title == "Feature PR"
        assert pr.author_login == "dev1"
        assert pr.additions == 100
        assert pr.to_dict()["number"] == 42

    def test_github_issue_model(self) -> None:
        data = {
            "number": 101,
            "title": "Bug report",
            "state": "open",
            "user": {"login": "user1", "id": 456},
            "created_at": "2024-01-01T00:00:00Z",
            "updated_at": "2024-01-01T00:00:00Z",
            "labels": [{"name": "bug"}],
            "comments": 3,
        }
        issue = GitHubIssue.from_api(data)
        assert issue.number == 101
        assert issue.title == "Bug report"
        assert issue.comments_count == 3
        assert "bug" in issue.labels
        assert issue.to_dict()["number"] == 101

    def test_github_review_model(self) -> None:
        data = {
            "id": 999,
            "user": {"login": "reviewer1", "id": 789},
            "state": "APPROVED",
            "body": "LGTM",
            "submitted_at": "2024-01-01T02:00:00Z",
            "commit_id": "abcdef",
        }
        review = GitHubReview.from_api(data, pr_number=42)
        assert review.id == 999
        assert review.pr_number == 42
        assert review.reviewer_login == "reviewer1"
        assert review.state == "APPROVED"
        assert review.to_dict()["id"] == 999

    def test_collection_job_model(self) -> None:
        job = CollectionJob(
            id="job_1",
            repo_owner="owner",
            repo_name="repo",
            status=CollectionStatus.PENDING,
        )
        assert job.id == "job_1"
        assert job.status == CollectionStatus.PENDING
        assert job.to_dict()["status"] == "pending"


class TestCollectionStatus:
    """Tests for CollectionStatus enum."""

    def test_status_values(self) -> None:
        assert CollectionStatus.PENDING.value == "pending"
        assert CollectionStatus.RUNNING.value == "running"
        assert CollectionStatus.COMPLETED.value == "completed"
        assert CollectionStatus.FAILED.value == "failed"
        assert CollectionStatus.CANCELLED.value == "cancelled"


if __name__ == "__main__":
    pytest.main([__file__, "-v"])