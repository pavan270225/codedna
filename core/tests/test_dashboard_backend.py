"""Tests for dashboard_backend module."""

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


class TestDashboardConfig:
    """Tests for DashboardConfig model."""

    def test_default_config(self):
        config = DashboardConfig()
        assert config.host == "0.0.0.0"
        assert config.port == 8080
        assert config.cors_origins == ["*"]
        assert config.enable_websocket is True
        assert config.log_level == "info"

    def test_custom_config(self):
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

    def test_to_dict(self):
        config = DashboardConfig(host="127.0.0.1", port=9000)
        d = config.to_dict()
        assert d["host"] == "127.0.0.1"
        assert d["port"] == 9000

    def test_from_dict(self):
        data = {"host": "127.0.0.1", "port": 9000, "cors_origins": ["*"], "enable_websocket": True, "log_level": "info"}
        config = DashboardConfig.from_dict(data)
        assert config.host == "127.0.0.1"
        assert config.port == 9000


class TestAPIResponse:
    """Tests for APIResponse model."""

    def test_success_response(self):
        response = APIResponse(success=True, data={"key": "value"})
        assert response.success is True
        assert response.data == {"key": "value"}
        assert response.error is None

    def test_error_response(self):
        response = APIResponse(success=False, error="Something went wrong")
        assert response.success is False
        assert response.data is None
        assert response.error == "Something went wrong"

    def test_to_dict(self):
        response = APIResponse(success=True, data={"test": 123})
        d = response.to_dict()
        assert d["success"] is True
        assert d["data"] == {"test": 123}


class TestWebSocketMessage:
    """Tests for WebSocketMessage model."""

    def test_message_creation(self):
        msg = WebSocketMessage(type="attribution_update", payload={"file": "test.py", "lines": 10})
        assert msg.type == "attribution_update"
        assert msg.payload == {"file": "test.py", "lines": 10}

    def test_to_dict(self):
        msg = WebSocketMessage(type="ratio_update", payload={"human": 100, "ai": 50})
        d = msg.to_dict()
        assert d["type"] == "ratio_update"
        assert d["payload"] == {"human": 100, "ai": 50}


class TestTimeSeriesData:
    """Tests for TimeSeriesData model."""

    def test_creation(self):
        data = TimeSeriesData(timestamp="2024-01-01T00:00:00", value=10.5, label="Test")
        assert data.timestamp == "2024-01-01T00:00:00"
        assert data.value == 10.5
        assert data.label == "Test"

    def test_to_dict(self):
        data = TimeSeriesData(timestamp="2024-01-01T00:00:00", value=10.5)
        d = data.to_dict()
        assert d["timestamp"] == "2024-01-01T00:00:00"
        assert d["value"] == 10.5


class TestHeatmapData:
    """Tests for HeatmapData model."""

    def test_creation(self):
        data = HeatmapData(date="2024-01-01", value=5.0, label="5 commits")
        assert data.date == "2024-01-01"
        assert data.value == 5.0
        assert data.label == "5 commits"

    def test_to_dict(self):
        data = HeatmapData(date="2024-01-01", value=5.0)
        d = data.to_dict()
        assert d["date"] == "2024-01-01"
        assert d["value"] == 5.0


class TestDashboardBackend:
    """Tests for DashboardBackend class."""

    @pytest.fixture
    def backend(self):
        config = DashboardConfig(port=0)  # Use port 0 for auto-assignment
        return DashboardBackend(config)

    def test_backend_creation(self, backend):
        assert backend.config.port == 0
        assert backend.app is not None
        assert not backend.is_running()

    def test_app_routes(self, backend):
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
    def client(self):
        config = DashboardConfig(port=0)
        backend = DashboardBackend(config)
        return TestClient(backend.app)

    def test_health_endpoint(self, client):
        response = client.get("/api/health")
        assert response.status_code == 200
        data = response.json()
        assert data["success"] is True
        assert data["data"]["status"] == "ok"

    def test_status_endpoint(self, client):
        response = client.get("/api/status")
        assert response.status_code == 200
        data = response.json()
        assert data["success"] is True
        assert "total_files" in data["data"]
        assert "total_attributions" in data["data"]

    def test_ratio_endpoint(self, client):
        response = client.get("/api/ratio")
        assert response.status_code == 200
        data = response.json()
        assert data["success"] is True
        assert "human" in data["data"]
        assert "ai" in data["data"]
        assert "total" in data["data"]
        assert "human_pct" in data["data"]

    def test_files_endpoint(self, client):
        response = client.get("/api/files")
        assert response.status_code == 200
        data = response.json()
        assert data["success"] is True
        assert isinstance(data["data"]["files"], list)

    def test_attributions_endpoint(self, client):
        response = client.get("/api/attributions")
        assert response.status_code == 200
        data = response.json()
        assert data["success"] is True
        assert "attributions" in data["data"]


class TestDashboardServerManagement:
    """Tests for server start/stop/status functions."""

    @pytest.mark.asyncio
    async def test_start_stop_status(self):
        # Test start
        result = await start_dashboard_server(host="127.0.0.1", port=0)  # port 0 = auto
        assert result["success"] is True
        assert "url" in result

        # Test status
        status = get_dashboard_status()
        assert status["running"] is True
        assert status["config"] is not None
        assert status["config"]["host"] == "127.0.0.1"

        # Test stop
        result = await stop_dashboard_server()
        assert result["success"] is True

        # Verify stopped
        status = get_dashboard_status()
        assert status["running"] is False

    @pytest.mark.asyncio
    async def test_start_twice_fails(self):
        await start_dashboard_server(host="127.0.0.1", port=0)
        result = await start_dashboard_server(host="127.0.0.1", port=0)
        assert result["success"] is False
        assert "already running" in result["error"]
        await stop_dashboard_server()


if __name__ == "__main__":
    pytest.main([__file__, "-v"])