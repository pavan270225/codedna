"""GitHub API integration: authentication, rate limiting, data collection."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta
from enum import Enum
from pathlib import Path
from typing import Any
import json
import logging
import os
import time
from urllib.parse import urljoin

import httpx
from tenacity import (
    retry,
    retry_if_exception_type,
    stop_after_attempt,
    wait_exponential,
)

logger = logging.getLogger(__name__)


class GitHubAuthType(str, Enum):
    """Authentication type for GitHub API."""

    PAT = "pat"  # Personal Access Token
    OAUTH = "oauth"  # OAuth token


@dataclass(slots=True)
class GitHubAuth:
    """GitHub authentication configuration."""

    auth_type: GitHubAuthType = GitHubAuthType.PAT
    token: str | None = None
    token_env: str = "GITHUB_TOKEN"
    oauth_client_id: str | None = None
    oauth_client_secret: str | None = None

    def resolve_token(self) -> str | None:
        """Resolve token from config or environment."""
        if self.token:
            return self.token
        return os.environ.get(self.token_env)

    def is_configured(self) -> bool:
        """Check if authentication is configured."""
        return self.resolve_token() is not None


@dataclass(slots=True)
class GitHubRateLimit:
    """GitHub API rate limit status."""

    limit: int
    remaining: int
    reset_at: datetime
    used: int
    resource: str = "core"

    @property
    def is_exhausted(self) -> bool:
        return self.remaining <= 0

    @property
    def reset_seconds(self) -> float:
        return max((self.reset_at - datetime.now()).total_seconds(), 0)

    def to_dict(self) -> dict[str, Any]:
        return {
            "limit": self.limit,
            "remaining": self.remaining,
            "reset_at": self.reset_at.isoformat(),
            "used": self.used,
            "resource": self.resource,
            "is_exhausted": self.is_exhausted,
            "reset_seconds": self.reset_seconds,
        }

    @classmethod
    def from_headers(cls, headers: dict[str, str], resource: str = "core") -> GitHubRateLimit | None:
        """Create from GitHub rate limit headers."""
        try:
            limit = int(headers.get("x-ratelimit-limit", "0"))
            remaining = int(headers.get("x-ratelimit-remaining", "0"))
            reset_ts = int(headers.get("x-ratelimit-reset", "0"))
            used = int(headers.get("x-ratelimit-used", "0"))
            return cls(
                limit=limit,
                remaining=remaining,
                reset_at=datetime.fromtimestamp(reset_ts),
                used=used,
                resource=resource,
            )
        except (ValueError, KeyError):
            return None


@dataclass(slots=True)
class GitHubRepo:
    """GitHub repository metadata."""

    owner: str
    name: str
    full_name: str
    description: str | None = None
    private: bool = False
    default_branch: str = "main"
    html_url: str = ""
    clone_url: str = ""
    ssh_url: str = ""
    language: str | None = None
    stars: int = 0
    forks: int = 0
    open_issues: int = 0
    created_at: datetime | None = None
    updated_at: datetime | None = None
    pushed_at: datetime | None = None

    @property
    def repo_id(self) -> str:
        return f"{self.owner}/{self.name}"

    def to_dict(self) -> dict[str, Any]:
        return {
            "owner": self.owner,
            "name": self.name,
            "full_name": self.full_name,
            "description": self.description,
            "private": self.private,
            "default_branch": self.default_branch,
            "html_url": self.html_url,
            "clone_url": self.clone_url,
            "ssh_url": self.ssh_url,
            "language": self.language,
            "stars": self.stars,
            "forks": self.forks,
            "open_issues": self.open_issues,
            "created_at": self.created_at.isoformat() if self.created_at else None,
            "updated_at": self.updated_at.isoformat() if self.updated_at else None,
            "pushed_at": self.pushed_at.isoformat() if self.pushed_at else None,
        }

    @classmethod
    def from_api(cls, data: dict[str, Any]) -> GitHubRepo:
        """Create from GitHub API response."""
        return cls(
            owner=data.get("owner", {}).get("login", ""),
            name=data.get("name", ""),
            full_name=data.get("full_name", ""),
            description=data.get("description"),
            private=data.get("private", False),
            default_branch=data.get("default_branch", "main"),
            html_url=data.get("html_url", ""),
            clone_url=data.get("clone_url", ""),
            ssh_url=data.get("ssh_url", ""),
            language=data.get("language"),
            stars=data.get("stargazers_count", 0),
            forks=data.get("forks_count", 0),
            open_issues=data.get("open_issues_count", 0),
            created_at=datetime.fromisoformat(data["created_at"].replace("Z", "+00:00")) if data.get("created_at") else None,
            updated_at=datetime.fromisoformat(data["updated_at"].replace("Z", "+00:00")) if data.get("updated_at") else None,
            pushed_at=datetime.fromisoformat(data["pushed_at"].replace("Z", "+00:00")) if data.get("pushed_at") else None,
        )


@dataclass(slots=True)
class GitHubCommit:
    """GitHub commit data."""

    sha: str
    message: str
    author_name: str
    author_email: str
    author_date: datetime
    committer_name: str
    committer_email: str
    committer_date: datetime
    url: str
    html_url: str
    parents: list[str] = field(default_factory=list)
    stats: dict[str, int] = field(default_factory=dict)  # additions, deletions, total
    files: list[dict[str, Any]] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "sha": self.sha,
            "message": self.message,
            "author_name": self.author_name,
            "author_email": self.author_email,
            "author_date": self.author_date.isoformat(),
            "committer_name": self.committer_name,
            "committer_email": self.committer_email,
            "committer_date": self.committer_date.isoformat(),
            "url": self.url,
            "html_url": self.html_url,
            "parents": self.parents,
            "stats": self.stats,
            "files": self.files,
        }

    @classmethod
    def from_api(cls, data: dict[str, Any]) -> GitHubCommit:
        """Create from GitHub API commit response."""
        commit_data = data.get("commit", data)
        author = commit_data.get("author", {})
        committer = commit_data.get("committer", {})
        return cls(
            sha=data.get("sha", ""),
            message=commit_data.get("message", ""),
            author_name=author.get("name", ""),
            author_email=author.get("email", ""),
            author_date=datetime.fromisoformat(author.get("date", "").replace("Z", "+00:00")) if author.get("date") else datetime.now(),
            committer_name=committer.get("name", ""),
            committer_email=committer.get("email", ""),
            committer_date=datetime.fromisoformat(committer.get("date", "").replace("Z", "+00:00")) if committer.get("date") else datetime.now(),
            url=data.get("url", ""),
            html_url=data.get("html_url", ""),
            parents=[p.get("sha", "") for p in data.get("parents", [])],
            stats=data.get("stats", {}),
            files=data.get("files", []),
        )


@dataclass(slots=True)
class GitHubPR:
    """GitHub pull request data."""

    number: int
    title: str
    state: str  # open, closed, merged
    author_login: str
    author_id: int
    created_at: datetime
    updated_at: datetime
    closed_at: datetime | None = None
    merged_at: datetime | None = None
    base_branch: str = ""
    head_branch: str = ""
    base_repo: str = ""
    head_repo: str = ""
    url: str = ""
    html_url: str = ""
    additions: int = 0
    deletions: int = 0
    changed_files: int = 0
    labels: list[str] = field(default_factory=list)
    reviewers: list[str] = field(default_factory=list)
    assignees: list[str] = field(default_factory=list)
    is_draft: bool = False
    merged: bool = False
    merge_commit_sha: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "number": self.number,
            "title": self.title,
            "state": self.state,
            "author_login": self.author_login,
            "author_id": self.author_id,
            "created_at": self.created_at.isoformat(),
            "updated_at": self.updated_at.isoformat(),
            "closed_at": self.closed_at.isoformat() if self.closed_at else None,
            "merged_at": self.merged_at.isoformat() if self.merged_at else None,
            "base_branch": self.base_branch,
            "head_branch": self.head_branch,
            "base_repo": self.base_repo,
            "head_repo": self.head_repo,
            "url": self.url,
            "html_url": self.html_url,
            "additions": self.additions,
            "deletions": self.deletions,
            "changed_files": self.changed_files,
            "labels": self.labels,
            "reviewers": self.reviewers,
            "assignees": self.assignees,
            "is_draft": self.is_draft,
            "merged": self.merged,
            "merge_commit_sha": self.merge_commit_sha,
        }

    @classmethod
    def from_api(cls, data: dict[str, Any]) -> GitHubPR:
        """Create from GitHub API PR response."""
        base = data.get("base", {})
        head = data.get("head", {})
        base_repo = base.get("repo", {})
        head_repo = head.get("repo", {})
        return cls(
            number=data.get("number", 0),
            title=data.get("title", ""),
            state=data.get("state", "open"),
            author_login=data.get("user", {}).get("login", ""),
            author_id=data.get("user", {}).get("id", 0),
            created_at=datetime.fromisoformat(data["created_at"].replace("Z", "+00:00")) if data.get("created_at") else datetime.now(),
            updated_at=datetime.fromisoformat(data["updated_at"].replace("Z", "+00:00")) if data.get("updated_at") else datetime.now(),
            closed_at=datetime.fromisoformat(data["closed_at"].replace("Z", "+00:00")) if data.get("closed_at") else None,
            merged_at=datetime.fromisoformat(data["merged_at"].replace("Z", "+00:00")) if data.get("merged_at") else None,
            base_branch=base.get("ref", ""),
            head_branch=head.get("ref", ""),
            base_repo=base_repo.get("full_name", ""),
            head_repo=head_repo.get("full_name", ""),
            url=data.get("url", ""),
            html_url=data.get("html_url", ""),
            additions=data.get("additions", 0),
            deletions=data.get("deletions", 0),
            changed_files=data.get("changed_files", 0),
            labels=[l.get("name", "") for l in data.get("labels", [])],
            reviewers=[r.get("login", "") for r in data.get("requested_reviewers", [])],
            assignees=[a.get("login", "") for a in data.get("assignees", [])],
            is_draft=data.get("draft", False),
            merged=data.get("merged", False),
            merge_commit_sha=data.get("merge_commit_sha"),
        )


@dataclass(slots=True)
class GitHubIssue:
    """GitHub issue data."""

    number: int
    title: str
    state: str  # open, closed
    author_login: str
    author_id: int
    created_at: datetime
    updated_at: datetime
    closed_at: datetime | None = None
    labels: list[str] = field(default_factory=list)
    assignees: list[str] = field(default_factory=list)
    comments_count: int = 0
    url: str = ""
    html_url: str = ""
    is_pr: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {
            "number": self.number,
            "title": self.title,
            "state": self.state,
            "author_login": self.author_login,
            "author_id": self.author_id,
            "created_at": self.created_at.isoformat(),
            "updated_at": self.updated_at.isoformat(),
            "closed_at": self.closed_at.isoformat() if self.closed_at else None,
            "labels": self.labels,
            "assignees": self.assignees,
            "comments_count": self.comments_count,
            "url": self.url,
            "html_url": self.html_url,
            "is_pr": self.is_pr,
        }

    @classmethod
    def from_api(cls, data: dict[str, Any]) -> GitHubIssue:
        """Create from GitHub API issue response."""
        return cls(
            number=data.get("number", 0),
            title=data.get("title", ""),
            state=data.get("state", "open"),
            author_login=data.get("user", {}).get("login", ""),
            author_id=data.get("user", {}).get("id", 0),
            created_at=datetime.fromisoformat(data["created_at"].replace("Z", "+00:00")) if data.get("created_at") else datetime.now(),
            updated_at=datetime.fromisoformat(data["updated_at"].replace("Z", "+00:00")) if data.get("updated_at") else datetime.now(),
            closed_at=datetime.fromisoformat(data["closed_at"].replace("Z", "+00:00")) if data.get("closed_at") else None,
            labels=[l.get("name", "") for l in data.get("labels", [])],
            assignees=[a.get("login", "") for a in data.get("assignees", [])],
            comments_count=data.get("comments", 0),
            url=data.get("url", ""),
            html_url=data.get("html_url", ""),
            is_pr="pull_request" in data,
        )


@dataclass(slots=True)
class GitHubReview:
    """GitHub PR review data."""

    id: int
    pr_number: int
    reviewer_login: str
    reviewer_id: int
    state: str  # approved, changes_requested, commented, dismissed
    body: str
    submitted_at: datetime
    commit_id: str
    html_url: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "pr_number": self.pr_number,
            "reviewer_login": self.reviewer_login,
            "reviewer_id": self.reviewer_id,
            "state": self.state,
            "body": self.body,
            "submitted_at": self.submitted_at.isoformat(),
            "commit_id": self.commit_id,
            "html_url": self.html_url,
        }

    @classmethod
    def from_api(cls, data: dict[str, Any], pr_number: int) -> GitHubReview:
        """Create from GitHub API review response."""
        return cls(
            id=data.get("id", 0),
            pr_number=pr_number,
            reviewer_login=data.get("user", {}).get("login", ""),
            reviewer_id=data.get("user", {}).get("id", 0),
            state=data.get("state", "commented"),
            body=data.get("body", ""),
            submitted_at=datetime.fromisoformat(data["submitted_at"].replace("Z", "+00:00")) if data.get("submitted_at") else datetime.now(),
            commit_id=data.get("commit_id", ""),
            html_url=data.get("html_url", ""),
        )


class CollectionStatus(str, Enum):
    """Status of a collection job."""

    PENDING = "pending"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"


@dataclass(slots=True)
class CollectionJob:
    """GitHub data collection job."""

    id: str
    repo_owner: str
    repo_name: str
    status: CollectionStatus = CollectionStatus.PENDING
    since: datetime | None = None
    until: datetime | None = None
    data_types: list[str] = field(default_factory=lambda: ["commits", "prs", "issues", "reviews"])
    progress: float = 0.0
    total_items: int = 0
    collected_items: int = 0
    error: str | None = None
    started_at: datetime | None = None
    completed_at: datetime | None = None
    rate_limit: GitHubRateLimit | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "repo_owner": self.repo_owner,
            "repo_name": self.repo_name,
            "status": self.status.value,
            "since": self.since.isoformat() if self.since else None,
            "until": self.until.isoformat() if self.until else None,
            "data_types": self.data_types,
            "progress": self.progress,
            "total_items": self.total_items,
            "collected_items": self.collected_items,
            "error": self.error,
            "started_at": self.started_at.isoformat() if self.started_at else None,
            "completed_at": self.completed_at.isoformat() if self.completed_at else None,
            "rate_limit": self.rate_limit.to_dict() if self.rate_limit else None,
        }


class GitHubClient:
    """GitHub API client with authentication, rate limiting, and retry logic."""

    BASE_URL = "https://api.github.com/"
    DEFAULT_TIMEOUT = 30.0
    MAX_RETRIES = 3

    def __init__(
        self,
        auth: GitHubAuth | None = None,
        cache_ttl: int = 3600,  # seconds
        rate_limit_buffer: int = 100,  # requests to keep in reserve
        timeout: float = DEFAULT_TIMEOUT,
    ):
        self.auth = auth or GitHubAuth()
        self.cache_ttl = cache_ttl
        self.rate_limit_buffer = rate_limit_buffer
        self.timeout = timeout
        self._client: httpx.AsyncClient | None = None
        self._rate_limit: GitHubRateLimit | None = None
        self._cache: dict[str, tuple[Any, datetime]] = {}

    async def __aenter__(self) -> GitHubClient:
        self._client = httpx.AsyncClient(
            base_url=self.BASE_URL,
            timeout=httpx.Timeout(self.timeout),
            headers=self._get_headers(),
        )
        return self

    async def __aexit__(self, exc_type, exc_val, exc_tb) -> None:
        if self._client:
            await self._client.aclose()

    def _get_headers(self) -> dict[str, str]:
        headers = {
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
            "User-Agent": "CodeDNA/0.1.0",
        }
        token = self.auth.resolve_token()
        if token:
            headers["Authorization"] = f"Bearer {token}"
        return headers

    def _update_rate_limit(self, response: httpx.Response) -> None:
        rate_limit = GitHubRateLimit.from_headers(dict(response.headers))
        if rate_limit:
            self._rate_limit = rate_limit

    def get_rate_limit(self) -> GitHubRateLimit | None:
        return self._rate_limit

    def _cache_get(self, key: str) -> Any | None:
        if key in self._cache:
            value, expires = self._cache[key]
            if datetime.now() < expires:
                return value
            del self._cache[key]
        return None

    def _cache_set(self, key: str, value: Any) -> None:
        self._cache[key] = (value, datetime.now() + timedelta(seconds=self.cache_ttl))

    @retry(
        retry=retry_if_exception_type((httpx.TimeoutException, httpx.NetworkError, httpx.HTTPStatusError)),
        wait=wait_exponential(multiplier=1, min=2, max=30),
        stop=stop_after_attempt(MAX_RETRIES),
    )
    async def _request(
        self,
        method: str,
        path: str,
        params: dict[str, Any] | None = None,
        json_data: dict[str, Any] | None = None,
    ) -> httpx.Response:
        if not self._client:
            raise RuntimeError("Client not initialized. Use async context manager.")

        # Check rate limit before request
        if self._rate_limit and self._rate_limit.remaining <= self.rate_limit_buffer:
            wait_time = self._rate_limit.reset_seconds + 1
            logger.warning(f"Rate limit near exhausted. Waiting {wait_time:.0f}s")
            await asyncio.sleep(wait_time)

        response = await self._client.request(method, path, params=params, json=json_data)
        self._update_rate_limit(response)

        if response.status_code >= 400:
            response.raise_for_status()

        return response

    async def get(self, path: str, params: dict[str, Any] | None = None, use_cache: bool = True) -> Any:
        cache_key = f"GET:{path}:{json.dumps(params, sort_keys=True) if params else ''}"
        if use_cache:
            cached = self._cache_get(cache_key)
            if cached is not None:
                return cached

        response = await self._request("GET", path, params=params)
        data = response.json()
        if use_cache:
            self._cache_set(cache_key, data)
        return data

    async def test_connection(self) -> dict[str, Any]:
        """Test GitHub API connection and authentication."""
        try:
            user = await self.get("user")
            rate_limit = await self.get("rate_limit", use_cache=False)
            return {
                "success": True,
                "user": user.get("login"),
                "user_id": user.get("id"),
                "rate_limit": rate_limit,
            }
        except Exception as e:
            return {"success": False, "error": str(e)}

    async def get_repo(self, owner: str, name: str) -> GitHubRepo:
        """Get repository metadata."""
        data = await self.get(f"repos/{owner}/{name}")
        return GitHubRepo.from_api(data)

    async def list_repos(self, owner: str | None = None, per_page: int = 30, page: int = 1) -> list[GitHubRepo]:
        """List repositories for user or organization."""
        if owner:
            path = f"users/{owner}/repos"
        else:
            path = "user/repos"
        data = await self.get(path, params={"per_page": per_page, "page": page, "sort": "updated"})
        return [GitHubRepo.from_api(r) for r in data]

    async def _paginate(
        self,
        path: str,
        params: dict[str, Any] | None = None,
        max_pages: int | None = None,
    ) -> list[Any]:
        """Handle pagination for list endpoints."""
        params = params or {}
        params.setdefault("per_page", 100)
        all_items = []
        page = 1

        while True:
            if max_pages and page > max_pages:
                break
            current_params = {**params, "page": page}
            data = await self.get(path, params=current_params)
            if not data:
                break
            all_items.extend(data)
            if len(data) < params["per_page"]:
                break
            page += 1
        return all_items

    async def get_commits(
        self,
        owner: str,
        name: str,
        since: datetime | None = None,
        until: datetime | None = None,
        author: str | None = None,
        max_pages: int | None = None,
    ) -> list[GitHubCommit]:
        """Get commits for a repository."""
        params: dict[str, Any] = {}
        if since:
            params["since"] = since.isoformat()
        if until:
            params["until"] = until.isoformat()
        if author:
            params["author"] = author

        data = await self._paginate(f"repos/{owner}/{name}/commits", params, max_pages)
        return [GitHubCommit.from_api(c) for c in data]

    async def get_commit(self, owner: str, name: str, sha: str) -> GitHubCommit:
        """Get a single commit with full details."""
        data = await self.get(f"repos/{owner}/{name}/commits/{sha}")
        return GitHubCommit.from_api(data)

    async def get_pull_requests(
        self,
        owner: str,
        name: str,
        state: str = "all",  # open, closed, all
        since: datetime | None = None,
        until: datetime | None = None,
        max_pages: int | None = None,
    ) -> list[GitHubPR]:
        """Get pull requests for a repository."""
        params = {"state": state, "sort": "updated", "direction": "desc"}
        if since:
            # Note: GitHub API doesn't support since/until for PRs directly
            # We'll filter client-side
            pass

        data = await self._paginate(f"repos/{owner}/{name}/pulls", params, max_pages)
        prs = [GitHubPR.from_api(p) for p in data]

        # Client-side filtering for since/until
        if since:
            prs = [p for p in prs if p.created_at >= since]
        if until:
            prs = [p for p in prs if p.created_at <= until]

        return prs

    async def get_pull_request(self, owner: str, name: str, number: int) -> GitHubPR:
        """Get a single pull request with full details."""
        data = await self.get(f"repos/{owner}/{name}/pulls/{number}")
        return GitHubPR.from_api(data)

    async def get_pull_request_reviews(
        self,
        owner: str,
        name: str,
        pr_number: int,
        max_pages: int | None = None,
    ) -> list[GitHubReview]:
        """Get reviews for a pull request."""
        data = await self._paginate(f"repos/{owner}/{name}/pulls/{pr_number}/reviews", max_pages=max_pages)
        return [GitHubReview.from_api(r, pr_number) for r in data]

    async def get_issues(
        self,
        owner: str,
        name: str,
        state: str = "all",  # open, closed, all
        since: datetime | None = None,
        until: datetime | None = None,
        max_pages: int | None = None,
    ) -> list[GitHubIssue]:
        """Get issues for a repository (excludes PRs)."""
        params = {"state": state, "sort": "updated", "direction": "desc"}
        data = await self._paginate(f"repos/{owner}/{name}/issues", params, max_pages)
        issues = [GitHubIssue.from_api(i) for i in data if not i.is_pr]

        # Client-side filtering
        if since:
            issues = [i for i in issues if i.created_at >= since]
        if until:
            issues = [i for i in issues if i.created_at <= until]

        return issues

    async def collect_repo_data(
        self,
        owner: str,
        name: str,
        since: datetime | None = None,
        until: datetime | None = None,
        data_types: list[str] | None = None,
        progress_callback: callable | None = None,
    ) -> dict[str, Any]:
        """Collect multiple data types from a repository."""
        data_types = data_types or ["commits", "prs", "issues", "reviews"]
        results: dict[str, Any] = {}
        total_items = 0
        collected = 0

        # First, get counts for progress tracking
        if "commits" in data_types:
            try:
                commits = await self.get_commits(owner, name, since, until)
                results["commits"] = [c.to_dict() for c in commits]
                total_items += len(commits)
            except Exception as e:
                logger.error(f"Failed to collect commits: {e}")
                results["commits"] = {"error": str(e)}

        if "prs" in data_types:
            try:
                prs = await self.get_pull_requests(owner, name, since=since, until=until)
                results["prs"] = [p.to_dict() for p in prs]
                total_items += len(prs)

                # Get reviews for each PR
                if "reviews" in data_types:
                    all_reviews = []
                    for pr in prs:
                        try:
                            reviews = await self.get_pull_request_reviews(owner, name, pr["number"])
                            all_reviews.extend([r.to_dict() for r in reviews])
                        except Exception as e:
                            logger.warning(f"Failed to get reviews for PR {pr['number']}: {e}")
                    results["reviews"] = all_reviews
                    total_items += len(all_reviews)
            except Exception as e:
                logger.error(f"Failed to collect PRs: {e}")
                results["prs"] = {"error": str(e)}

        if "issues" in data_types:
            try:
                issues = await self.get_issues(owner, name, since=since, until=until)
                results["issues"] = [i.to_dict() for i in issues]
                total_items += len(issues)
            except Exception as e:
                logger.error(f"Failed to collect issues: {e}")
                results["issues"] = {"error": str(e)}

        results["rate_limit"] = self._rate_limit.to_dict() if self._rate_limit else None
        return results


# Synchronous wrapper for CLI usage
import asyncio


class GitHubClientSync:
    """Synchronous wrapper for GitHubClient."""

    def __init__(
        self,
        auth: GitHubAuth | None = None,
        cache_ttl: int = 3600,
        rate_limit_buffer: int = 100,
        timeout: float = 30.0,
    ):
        self._async_client = GitHubClient(auth, cache_ttl, rate_limit_buffer, timeout)

    def _run(self, coro):
        return asyncio.run(coro)

    def __enter__(self):
        self._run(self._async_client.__aenter__())
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        self._run(self._async_client.__aexit__(exc_type, exc_val, exc_tb))

    def test_connection(self) -> dict[str, Any]:
        return self._run(self._async_client.test_connection())

    def get_rate_limit(self) -> GitHubRateLimit | None:
        return self._async_client.get_rate_limit()

    def get_repo(self, owner: str, name: str) -> GitHubRepo:
        return self._run(self._async_client.get_repo(owner, name))

    def list_repos(self, owner: str | None = None, per_page: int = 30, page: int = 1) -> list[GitHubRepo]:
        return self._run(self._async_client.list_repos(owner, per_page, page))

    def get_commits(
        self,
        owner: str,
        name: str,
        since: datetime | None = None,
        until: datetime | None = None,
        author: str | None = None,
        max_pages: int | None = None,
    ) -> list[GitHubCommit]:
        return self._run(self._async_client.get_commits(owner, name, since, until, author, max_pages))

    def get_pull_requests(
        self,
        owner: str,
        name: str,
        state: str = "all",
        since: datetime | None = None,
        until: datetime | None = None,
        max_pages: int | None = None,
    ) -> list[GitHubPR]:
        return self._run(self._async_client.get_pull_requests(owner, name, state, since, until, max_pages))

    def get_issues(
        self,
        owner: str,
        name: str,
        state: str = "all",
        since: datetime | None = None,
        until: datetime | None = None,
        max_pages: int | None = None,
    ) -> list[GitHubIssue]:
        return self._run(self._async_client.get_issues(owner, name, state, since, until, max_pages))

    def collect_repo_data(
        self,
        owner: str,
        name: str,
        since: datetime | None = None,
        until: datetime | None = None,
        data_types: list[str] | None = None,
        progress_callback: callable | None = None,
    ) -> dict[str, Any]:
        return self._run(self._async_client.collect_repo_data(owner, name, since, until, data_types, progress_callback))