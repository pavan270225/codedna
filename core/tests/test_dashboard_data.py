"""Tests for dashboard data models and backend."""

from __future__ import annotations

import asyncio
import json
from datetime import datetime
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from codedna.dashboard_backend import (
    DashboardBackend,
    DashboardConfig,
    APIResponse,
    WebSocketMessage,
    TimeSeriesData,
    HeatmapData,
    start_dashboard_server,
    stop_dashboard_server,
    get_dashboard_status,
)
from codedna.models import (
    AttributionLabel,
    ProvenanceHeader,
    ProvenanceRegion,
    ProductivityMetrics,
    WorkRhythm,
    BurnoutRisk,
    ActiveDay,
    TimeOfDayDistribution,
    SentimentScore,
    CommitMessageAnalysis,
    TopicModel,
    TopicDrift,
    KeywordTrend,
)


class TestDashboardConfig:
    """Tests for DashboardConfig model."""

    def test_default_config(self) -> None:
        config = DashboardConfig()
        assert config.host == "0.0.0.0"
        assert config.port == 8080
        assert config.cors_origins == ["*"]
        assert config.enable_websocket is True
        assert config.log_level == "info"

    def test_custom_config(self) -> None:
        config = DashboardConfig(
            host="127.0.0.1",
            port=9000,
            cors_origins=["http://localhost:3000"],
            enable_websocket=False,
            log_level="debug",
        )
        assert config.host == "127.0.0.1"
        assert config.port == 9000
        assert config.cors_origins == ["http://localhost:3000"]
        assert config.enable_websocket is False
        assert config.log_level == "debug"

    def test_to_dict(self) -> None:
        config = DashboardConfig(host="127.0.0.1", port=9000)
        d = config.to_dict()
        assert d["host"] == "127.0.0.1"
        assert d["port"] == 9000

    def test_from_dict(self) -> None:
        data = {"host": "127.0.0.1", "port": 9000, "cors_origins": ["*"], "enable_websocket": True, "log_level": "info"}
        config = DashboardConfig.from_dict(data)
        assert config.host == "127.0.0.1"
        assert config.port == 9000


class TestAPIResponse:
    """Tests for APIResponse model."""

    def test_success_response(self) -> None:
        response = APIResponse(success=True, data={"key": "value"})
        assert response.success is True
        assert response.data == {"key": "value"}
        assert response.error is None

    def test_error_response(self) -> None:
        response = APIResponse(success=False, error="Something went wrong")
        assert response.success is False
        assert response.data is None
        assert response.error == "Something went wrong"

    def test_to_dict(self) -> None:
        response = APIResponse(success=True, data={"test": 123})
        d = response.to_dict()
        assert d["success"] is True
        assert d["data"] == {"test": 123}


class TestWebSocketMessage:
    """Tests for WebSocketMessage model."""

    def test_message_creation(self) -> None:
        msg = WebSocketMessage(type="attribution_update", payload={"file": "test.py", "lines": 10})
        assert msg.type == "attribution_update"
        assert msg.payload == {"file": "test.py", "lines": 10}

    def test_to_dict(self) -> None:
        msg = WebSocketMessage(type="ratio_update", payload={"human": 100, "ai": 50})
        d = msg.to_dict()
        assert d["type"] == "ratio_update"
        assert d["payload"] == {"human": 100, "ai": 50}


class TestTimeSeriesData:
    """Tests for TimeSeriesData model."""

    def test_creation(self) -> None:
        data = TimeSeriesData(timestamp="2024-01-01T00:00:00", value=10.5, label="Test")
        assert data.timestamp == "2024-01-01T00:00:00"
        assert data.value == 10.5
        assert data.label == "Test"

    def test_to_dict(self) -> None:
        data = TimeSeriesData(timestamp="2024-01-01T00:00:00", value=10.5)
        d = data.to_dict()
        assert d["timestamp"] == "2024-01-01T00:00:00"
        assert d["value"] == 10.5


class TestHeatmapData:
    """Tests for HeatmapData model."""

    def test_creation(self) -> None:
        data = HeatmapData(date="2024-01-01", value=5.0, label="5 commits")
        assert data.date == "2024-01-01"
        assert data.value == 5.0
        assert data.label == "5 commits"

    def test_to_dict(self) -> None:
        data = HeatmapData(date="2024-01-01", value=5.0)
        d = data.to_dict()
        assert d["date"] == "2024-01-01"
        assert d["value"] == 5.0


class TestDashboardBackend:
    """Tests for DashboardBackend class."""

    @pytest.fixture
    def backend(self) -> DashboardBackend:
        config = DashboardConfig(port=0)
        return DashboardBackend(config)

    def test_backend_creation(self, backend: DashboardBackend) -> None:
        assert backend.config.port == 0
        assert backend.app is not None
        assert not backend.is_running()

    def test_app_routes(self, backend: DashboardBackend) -> None:
        """Test that all expected routes are registered."""
        routes = [route.path for route in backend.app.routes]
        expected_routes = [
            "/api/health",
            "/api/status",
            "/api/attributions",
            "/api/ratio",
            "/api/files",
            "/api/git/history",
            "/api/git/frequency",
            "/api/git/authors",
            "/api/git/code-changes",
            "/api/git/repo-stats",
            "/api/anomalies/detect",
            "/api/anomalies/summary",
            "/api/anomalies/author",
            "/api/nlp/analyze",
            "/api/nlp/topics",
            "/api/nlp/sentiment",
            "/api/nlp/drift",
            "/api/nlp/keywords",
            "/api/productivity/metrics",
            "/api/productivity/rhythm",
            "/api/productivity/burnout",
            "/api/productivity/active-days",
            "/api/productivity/timeseries",
            "/api/productivity/heatmap",
        ]
        for route in expected_routes:
            assert any(r.startswith(route) for r in routes), f"Route {route} not found"


class TestDashboardBackendAPI:
    """Integration tests for dashboard API endpoints."""

    @pytest.fixture
    def client(self) -> TestClient:
        config = DashboardConfig(port=0)
        backend = DashboardBackend(config)
        return TestClient(backend.app)

    def test_health_endpoint(self, client: TestClient) -> None:
        response = client.get("/api/health")
        assert response.status_code == 200
        data = response.json()
        assert data["success"] is True
        assert data["data"]["status"] == "ok"

    def test_status_endpoint(self, client: TestClient) -> None:
        response = client.get("/api/status")
        assert response.status_code == 200
        data = response.json()
        assert data["success"] is True
        assert "total_files" in data["data"]
        assert "total_attributions" in data["data"]

    def test_ratio_endpoint(self, client: TestClient) -> None:
        response = client.get("/api/ratio")
        assert response.status_code == 200
        data = response.json()
        assert data["success"] is True
        assert "human" in data["data"]
        assert "ai" in data["data"]
        assert "total" in data["data"]
        assert "human_pct" in data["data"]

    def test_files_endpoint(self, client: TestClient) -> None:
        response = client.get("/api/files")
        assert response.status_code == 200
        data = response.json()
        assert data["success"] is True
        assert isinstance(data["data"]["files"], list)

    def test_attributions_endpoint(self, client: TestClient) -> None:
        response = client.get("/api/attributions")
        assert response.status_code == 200
        data = response.json()
        assert data["success"] is True
        assert "attributions" in data["data"]


class TestDashboardServerManagement:
    """Tests for server start/stop/status functions."""

    @pytest.mark.asyncio
    async def test_start_stop_status(self) -> None:
        result = await start_dashboard_server(host="127.0.0.1", port=0)
        assert result["success"] is True
        assert "url" in result

        status = get_dashboard_status()
        assert status["running"] is True
        assert status["config"] is not None
        assert status["config"]["host"] == "127.0.0.1"

        result = await stop_dashboard_server()
        assert result["success"] is True

        status = get_dashboard_status()
        assert status["running"] is False

    @pytest.mark.asyncio
    async def test_start_twice_fails(self) -> None:
        await start_dashboard_server(host="127.0.0.1", port=0)
        result = await start_dashboard_server(host="127.0.0.1", port=0)
        assert result["success"] is False
        assert "already running" in result["error"]
        await stop_dashboard_server()


class TestDashboardModels:
    """Tests for dashboard data models."""

    def test_provenance_region(self) -> None:
        region = ProvenanceRegion(
            start_line=1,
            end_line=10,
            label=AttributionLabel.AI_GENERATED,
            confidence=0.9,
            author="copilot",
            rules=["speed", "bulk"],
        )
        assert region.start_line == 1
        assert region.end_line == 10
        assert region.label == AttributionLabel.AI_GENERATED

    def test_provenance_header(self) -> None:
        region = ProvenanceRegion(
            start_line=1,
            end_line=10,
            label=AttributionLabel.AI_GENERATED,
            confidence=0.9,
            author="copilot",
            rules=["speed"],
        )
        header = ProvenanceHeader(version=1, regions=[region], used_by=["vscode"], rules=[])
        assert header.version == 1
        assert len(header.regions) == 1

    def test_productivity_metrics(self) -> None:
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
        assert metrics.burnout_risk.risk_level == "low"

    def test_sentiment_score(self) -> None:
        score = SentimentScore(compound=0.5, positive=0.3, neutral=0.5, negative=0.2)
        assert score.label == "positive"

        score = SentimentScore(compound=-0.3, positive=0.1, neutral=0.7, negative=0.2)
        assert score.label == "negative"

        score = SentimentScore(compound=0.0, positive=0.3, neutral=0.4, negative=0.3)
        assert score.label == "neutral"

    def test_commit_message_analysis(self) -> None:
        analysis = CommitMessageAnalysis(
            commit_sha="abc123",
            author_email="test@example.com",
            author_name="Test User",
            timestamp=datetime.now(),
            message="Fix bug in login",
            sentiment=SentimentScore(compound=0.2, positive=0.3, neutral=0.5, negative=0.2),
            topics=["bug-fix"],
            topic_probs=[0.9],
            keywords=["fix", "bug", "login"],
            message_length=20,
            word_count=4,
        )
        d = analysis.to_dict()
        restored = CommitMessageAnalysis.from_dict(d)
        assert restored.commit_sha == "abc123"
        assert restored.author_email == "test@example.com"
        assert restored.topics == ["bug-fix"]
        assert restored.keywords == ["fix", "bug", "login"]

    def test_topic_model(self) -> None:
        topic = TopicModel(
            topic_id=0,
            label="Bug Fixes",
            keywords=["fix", "bug", "error"],
            commit_count=15,
            avg_sentiment=0.15,
            representative_messages=["Fix login bug", "Fix auth error"],
        )
        d = topic.to_dict()
        restored = TopicModel.from_dict(d)
        assert restored.topic_id == 0
        assert restored.label == "Bug Fixes"
        assert restored.keywords == ["fix", "bug", "error"]
        assert restored.commit_count == 15

    def test_topic_drift(self) -> None:
        drift = TopicDrift(
            topic_id=0,
            topic_label="Bug Fixes",
            windows=[
                {"window_start": "2024-01-01T00:00:00", "window_end": "2024-01-07T00:00:00", "commit_count": 5, "avg_sentiment": 0.2, "keywords": ["fix", "bug"]},
                {"window_start": "2024-01-08T00:00:00", "window_end": "2024-01-14T00:00:00", "commit_count": 3, "avg_sentiment": 0.1, "keywords": ["fix", "error"]},
            ],
        )
        d = drift.to_dict()
        restored = TopicDrift.from_dict(d)
        assert restored.topic_id == 0
        assert restored.topic_label == "Bug Fixes"
        assert len(restored.windows) == 2

    def test_keyword_trend(self) -> None:
        trend = KeywordTrend(
            keyword="refactor",
            windows=[
                {"window_start": "2024-01-01T00:00:00", "window_end": "2024-01-07T00:00:00", "count": 3, "tf_idf": 0.5},
                {"window_start": "2024-01-08T00:00:00", "window_end": "2024-01-14T00:00:00", "count": 5, "tf_idf": 0.8},
            ],
        )
        d = trend.to_dict()
        restored = KeywordTrend.from_dict(d)
        assert restored.keyword == "refactor"
        assert len(restored.windows) == 2

    def test_active_day(self) -> None:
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

    def test_time_of_day_distribution(self) -> None:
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

    def test_work_rhythm(self) -> None:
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

    def test_burnout_risk(self) -> None:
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


if __name__ == "__main__":
    pytest.main([__file__, "-v"])