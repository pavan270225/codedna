"""FastAPI backend for CodeDNA web dashboard."""

from __future__ import annotations

import asyncio
import json
import logging
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException, Query, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from pydantic import BaseModel, ConfigDict

from .store import Store
from .models import (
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
    DashboardConfig,
    APIResponse,
    WebSocketMessage,
    TimeSeriesData,
    HeatmapData,
)
from .git_analytics import GitAnalytics, GitCommit
from .anomaly_detector import AnomalyDetector, AnomalyConfig, AnomalyResult, TimeWindowAnomaly
from .nlp_analyzer import NLPAnalyzer
from .productivity_analyzer import ProductivityAnalyzer, ProductivityConfig
from .ai_code_classifier import AICodeClassifier, CodeBERTConfig, ClassificationResult
from .classifier import Classifier, ClassifierConfig, EditEvent

logger = logging.getLogger(__name__)


# ============================================================
# WebSocket connection manager
# ============================================================

class ConnectionManager:
    """Manages active WebSocket connections for real-time updates."""

    def __init__(self) -> None:
        self.active_connections: set[WebSocket] = set()
        self._lock = asyncio.Lock()

    async def connect(self, websocket: WebSocket) -> None:
        await websocket.accept()
        async with self._lock:
            self.active_connections.add(websocket)
        logger.info(f"WebSocket connected. Total: {len(self.active_connections)}")

    async def disconnect(self, websocket: WebSocket) -> None:
        async with self._lock:
            self.active_connections.discard(websocket)
        logger.info(f"WebSocket disconnected. Total: {len(self.active_connections)}")

    async def broadcast(self, message: WebSocketMessage) -> None:
        """Broadcast message to all connected clients."""
        async with self._lock:
            if not self.active_connections:
                return
            dead: set[WebSocket] = set()
            for ws in self.active_connections:
                try:
                    await ws.send_text(message.model_dump_json())
                except Exception:
                    dead.add(ws)
            for ws in dead:
                self.active_connections.discard(ws)

    async def send_personal(self, websocket: WebSocket, message: WebSocketMessage) -> None:
        """Send message to a specific client."""
        try:
            await websocket.send_text(message.model_dump_json())
        except Exception:
            await self.disconnect(websocket)


# ============================================================
# Dashboard Backend Application
# ============================================================

class DashboardBackend:
    """FastAPI backend for the CodeDNA web dashboard."""

    def __init__(self, config: DashboardConfig | None = None):
        self.config = config or DashboardConfig()
        self.store = Store()
        self.manager = ConnectionManager()
        self._server_task: asyncio.Task | None = None
        self._running = False
        self.app = self._create_app()

    def _create_app(self) -> FastAPI:
        """Create and configure the FastAPI application."""

        @asynccontextmanager
        async def lifespan(app: FastAPI):
            # Startup
            logger.info("Dashboard backend starting up")
            yield
            # Shutdown
            logger.info("Dashboard backend shutting down")
            await self.manager.broadcast(
                WebSocketMessage(type="shutdown", payload={"message": "Server shutting down"})
            )

        app = FastAPI(
            title="CodeDNA Dashboard API",
            description="Web dashboard for CodeDNA AI-code attribution analytics",
            version="0.1.0",
            lifespan=lifespan,
        )

        app.add_middleware(
            CORSMiddleware,
            allow_origins=self.config.cors_origins,
            allow_credentials=True,
            allow_methods=["*"],
            allow_headers=["*"],
        )

        # ---- Health & Status ----

        @app.get("/api/health", response_model=APIResponse)
        async def health() -> APIResponse:
            return APIResponse(success=True, data={"status": "ok"})

        @app.get("/api/status", response_model=APIResponse)
        async def get_status() -> APIResponse:
            all_attrs = self.store.get_all()
            human, ai = self.store.get_ratio()

            by_label: dict[str, int] = {}
            for attr in all_attrs:
                by_label[attr.label.value] = by_label.get(attr.label.value, 0) + len(attr)

            return APIResponse(success=True, data={
                "total_files": len(set(str(a.file) for a in all_attrs)),
                "total_attributions": len(all_attrs),
                "human_lines": human,
                "ai_lines": ai,
                "by_label": by_label,
                "server_running": self._running,
            })

        # ---- Attribution Endpoints ----

        @app.get("/api/attributions", response_model=APIResponse)
        async def get_attributions(
            file: str | None = Query(None, description="Filter by file path"),
            limit: int = Query(100, ge=1, le=1000),
            offset: int = Query(0, ge=0),
        ) -> APIResponse:
            if file:
                attrs = self.store.get_for_file(Path(file))
            else:
                attrs = self.store.get_all()

            attrs = attrs[offset:offset + limit]

            return APIResponse(success=True, data={
                "attributions": [a.to_dict() for a in attrs],
                "total": len(attrs),
                "offset": offset,
                "limit": limit,
            })

        @app.get("/api/ratio", response_model=APIResponse)
        async def get_global_ratio() -> APIResponse:
            human, ai = self.store.get_ratio()
            total = human + ai
            pct = (human / total * 100) if total > 0 else 0
            return APIResponse(success=True, data={"human": human, "ai": ai, "total": total, "human_pct": pct})

        @app.get("/api/ratio/{file_path:path}", response_model=APIResponse)
        async def get_file_ratio(file_path: str) -> APIResponse:
            attrs = self.store.get_for_file(Path(file_path))
            human = sum(len(a) for a in attrs if a.label == AttributionLabel.HUMAN)
            ai = sum(len(a) for a in attrs if a.label in {AttributionLabel.AI_GENERATED, AttributionLabel.AI_MODIFIED})
            ambiguous = sum(len(a) for a in attrs if a.label == AttributionLabel.AMBIGUOUS)
            total = human + ai + ambiguous
            pct = (human / total * 100) if total > 0 else 0
            return APIResponse(success=True, data={
                "file": file_path,
                "human": human,
                "ai": ai,
                "ambiguous": ambiguous,
                "total": total,
                "human_pct": pct,
            })

        @app.get("/api/files", response_model=APIResponse)
        async def get_files() -> APIResponse:
            all_attrs = self.store.get_all()
            files = sorted(set(str(a.file) for a in all_attrs))
            return APIResponse(success=True, data={"files": files})

        # ---- Git Analytics Endpoints ----

        def _parse_datetime(value: str | None) -> datetime | None:
            if not value:
                return None
            try:
                return datetime.fromisoformat(value.replace("Z", "+00:00"))
            except Exception:
                return None

        def _get_analytics(repo: str = ".") -> GitAnalytics:
            return GitAnalytics(repo)

        @app.get("/api/git/history", response_model=APIResponse)
        async def get_git_history(
            repo: str = Query(".", description="Repository path"),
            since: str | None = Query(None, description="ISO datetime"),
            until: str | None = Query(None, description="ISO datetime"),
            author: str | None = Query(None, description="Author filter"),
            max_count: int | None = Query(None, ge=1, description="Max commits"),
        ) -> APIResponse:
            analytics = _get_analytics(repo)
            commits = analytics.fetch_git_history(
                since=_parse_datetime(since),
                until=_parse_datetime(until),
                author=author,
                max_count=max_count,
            )
            if commits:
                self.store.add_git_commits_batch(commits)
            return APIResponse(success=True, data={"commits": [c.to_dict() for c in commits]})

        @app.get("/api/git/frequency", response_model=APIResponse)
        async def get_commit_frequency(
            repo: str = Query("."),
            since: str | None = Query(None),
            until: str | None = Query(None),
            author: str | None = Query(None),
        ) -> APIResponse:
            analytics = _get_analytics(repo)
            commits = analytics.fetch_git_history(
                since=_parse_datetime(since),
                until=_parse_datetime(until),
                author=author,
            )
            freq = analytics.get_commit_frequency(commits)
            return APIResponse(success=True, data={"frequency": freq.to_dict()})

        @app.get("/api/git/authors", response_model=APIResponse)
        async def get_author_stats(
            repo: str = Query("."),
            since: str | None = Query(None),
            until: str | None = Query(None),
        ) -> APIResponse:
            analytics = _get_analytics(repo)
            commits = analytics.fetch_git_history(
                since=_parse_datetime(since),
                until=_parse_datetime(until),
            )
            authors = analytics.get_author_stats(commits)
            return APIResponse(success=True, data={"authors": [a.to_dict() for a in authors]})

        @app.get("/api/git/code-changes", response_model=APIResponse)
        async def get_code_changes(
            repo: str = Query("."),
            since: str | None = Query(None),
            until: str | None = Query(None),
            author: str | None = Query(None),
        ) -> APIResponse:
            analytics = _get_analytics(repo)
            commits = analytics.fetch_git_history(
                since=_parse_datetime(since),
                until=_parse_datetime(until),
                author=author,
            )
            changes = analytics.get_code_changes(commits)
            return APIResponse(success=True, data={"code_changes": changes.to_dict()})

        @app.get("/api/git/repo-stats", response_model=APIResponse)
        async def get_repo_stats(
            repo: str = Query("."),
            since: str | None = Query(None),
            until: str | None = Query(None),
            author: str | None = Query(None),
        ) -> APIResponse:
            analytics = _get_analytics(repo)
            stats = analytics.get_repo_stats(
                since=_parse_datetime(since),
                until=_parse_datetime(until),
                author=author,
            )
            return APIResponse(success=True, data={"repo_stats": stats.to_dict()})

        # ---- Anomaly Detection Endpoints ----

        @app.post("/api/anomalies/detect", response_model=APIResponse)
        async def detect_anomalies(
            repo: str = Query("."),
            since: str | None = Query(None),
            until: str | None = Query(None),
            author: str | None = Query(None),
            contamination: float = Query(0.1, ge=0.0, le=0.5),
            window_days: int = Query(7, ge=1),
            late_night_hour: int = Query(22, ge=0, le=23),
            burst_threshold: float = Query(5.0, ge=1.0),
            gap_threshold_days: float = Query(14.0, ge=1.0),
            n_estimators: int = Query(100, ge=10),
            min_commits: int = Query(10, ge=1),
        ) -> APIResponse:
            config = AnomalyConfig(
                contamination=contamination,
                window_days=window_days,
                late_night_hour=late_night_hour,
                burst_threshold=burst_threshold,
                gap_threshold_days=gap_threshold_days,
                n_estimators=n_estimators,
                min_commits=min_commits,
            )
            detector = AnomalyDetector(config)
            result = detector.detect_anomalies(
                repo,
                since=_parse_datetime(since),
                until=_parse_datetime(until),
                author_email=author,
            )
            self.store.add_anomaly_result(result)

            # Broadcast anomaly alert if any found
            if result.total_anomalies > 0:
                await self.manager.broadcast(WebSocketMessage(
                    type="anomaly_alert",
                    payload={"repo": repo, "count": result.total_anomalies, "anomalies": result.commit_anomalies[:5]},
                ))

            return APIResponse(success=True, data={"result": result.to_dict()})

        @app.get("/api/anomalies/summary", response_model=APIResponse)
        async def get_anomaly_summary(repo: str = Query(".")) -> APIResponse:
            result = self.store.get_latest_anomaly_result(repo)
            if not result:
                return APIResponse(success=True, data={"summary": {"message": "No anomaly analysis found"}})

            detector = AnomalyDetector()
            summary = detector.get_anomaly_summary(result)
            return APIResponse(success=True, data={"summary": summary})

        @app.get("/api/anomalies/author", response_model=APIResponse)
        async def get_anomalies_for_author(
            repo: str = Query("."),
            author_email: str = Query(...),
        ) -> APIResponse:
            result = self.store.get_latest_anomaly_result(repo)
            if not result:
                return APIResponse(success=False, error="No anomaly analysis found")

            detector = AnomalyDetector()
            anomalies = detector.get_anomalies_for_author(result, author_email)
            return APIResponse(success=True, data={"anomalies": anomalies})

        # ---- NLP Analysis Endpoints ----

        @app.get("/api/nlp/analyze", response_model=APIResponse)
        async def analyze_commit_messages(
            repo: str = Query("."),
            since: str | None = Query(None),
            until: str | None = Query(None),
            author: str | None = Query(None),
            method: str = Query("auto"),
        ) -> APIResponse:
            analyzer = NLPAnalyzer()
            result = analyzer.analyze_commit_messages(
                repo,
                since=_parse_datetime(since),
                until=_parse_datetime(until),
                author_email=author,
                method=method,
            )
            return APIResponse(success=True, data=result)

        @app.get("/api/nlp/topics", response_model=APIResponse)
        async def get_topics(
            repo: str = Query("."),
            since: str | None = Query(None),
            until: str | None = Query(None),
            author: str | None = Query(None),
            num_topics: int | None = Query(None, ge=1),
        ) -> APIResponse:
            analyzer = NLPAnalyzer()
            if num_topics:
                from .nlp_analyzer import NLPAnalyzerConfig
                analyzer = NLPAnalyzer(NLPAnalyzerConfig(num_topics=num_topics))
            topics = analyzer.get_topics(
                repo,
                since=_parse_datetime(since),
                until=_parse_datetime(until),
                author_email=author,
            )
            return APIResponse(success=True, data={"topics": [t.to_dict() for t in topics]})

        @app.get("/api/nlp/sentiment", response_model=APIResponse)
        async def get_sentiment_timeline(
            repo: str = Query("."),
            since: str | None = Query(None),
            until: str | None = Query(None),
            author: str | None = Query(None),
            window_days: int | None = Query(None, ge=1),
        ) -> APIResponse:
            analyzer = NLPAnalyzer()
            timeline = analyzer.get_sentiment_timeline(
                repo,
                since=_parse_datetime(since),
                until=_parse_datetime(until),
                author_email=author,
                window_days=window_days,
            )
            return APIResponse(success=True, data={"timeline": timeline})

        @app.get("/api/nlp/drift", response_model=APIResponse)
        async def get_topic_drift(
            repo: str = Query("."),
            since: str | None = Query(None),
            until: str | None = Query(None),
            author: str | None = Query(None),
            window_days: int | None = Query(None, ge=1),
            num_topics: int | None = Query(None, ge=1),
        ) -> APIResponse:
            analyzer = NLPAnalyzer()
            if num_topics:
                from .nlp_analyzer import NLPAnalyzerConfig
                analyzer = NLPAnalyzer(NLPAnalyzerConfig(num_topics=num_topics))
            drifts = analyzer.get_topic_drift(
                repo,
                since=_parse_datetime(since),
                until=_parse_datetime(until),
                author_email=author,
                window_days=window_days,
                num_topics=num_topics,
            )
            return APIResponse(success=True, data={"drifts": [d.to_dict() for d in drifts]})

        @app.get("/api/nlp/keywords", response_model=APIResponse)
        async def get_keyword_trends(
            repo: str = Query("."),
            since: str | None = Query(None),
            until: str | None = Query(None),
            author: str | None = Query(None),
            window_days: int | None = Query(None, ge=1),
            top_n: int | None = Query(None, ge=1),
        ) -> APIResponse:
            analyzer = NLPAnalyzer()
            trends = analyzer.get_keyword_trends(
                repo,
                since=_parse_datetime(since),
                until=_parse_datetime(until),
                author_email=author,
                window_days=window_days,
                top_n=top_n,
            )
            return APIResponse(success=True, data={"trends": [t.to_dict() for t in trends]})

        # ---- Productivity Analysis Endpoints ----

        def _parse_productivity_config(config_data: dict | None) -> ProductivityConfig:
            if not config_data:
                return ProductivityConfig()
            return ProductivityConfig(
                work_hours_start=config_data.get("work_hours_start", 9),
                work_hours_end=config_data.get("work_hours_end", 17),
                late_night_threshold=config_data.get("late_night_threshold", 22),
                early_morning_threshold=config_data.get("early_morning_threshold", 6),
                weight_late_night=config_data.get("weight_late_night", 0.25),
                weight_weekend=config_data.get("weight_weekend", 0.20),
                weight_streak_broken=config_data.get("weight_streak_broken", 0.20),
                weight_velocity_drop=config_data.get("weight_velocity_drop", 0.20),
                weight_high_intensity=config_data.get("weight_high_intensity", 0.15),
                risk_low_threshold=config_data.get("risk_low_threshold", 0.3),
                risk_moderate_threshold=config_data.get("risk_moderate_threshold", 0.5),
                risk_high_threshold=config_data.get("risk_high_threshold", 0.7),
                min_commits=config_data.get("min_commits", 10),
                min_active_days=config_data.get("min_active_days", 5),
            )

        @app.get("/api/productivity/metrics", response_model=APIResponse)
        async def get_productivity_metrics(
            repo: str = Query("."),
            author: str | None = Query(None),
            since: str | None = Query(None),
            until: str | None = Query(None),
            work_hours_start: int | None = Query(None, ge=0, le=23),
            work_hours_end: int | None = Query(None, ge=0, le=23),
            config: str | None = Query(None, description="JSON config"),
        ) -> APIResponse:
            import json
            analyzer = ProductivityAnalyzer()
            if config:
                analyzer.config = _parse_productivity_config(json.loads(config))

            metrics = analyzer.analyze(
                repo_path=repo,
                author_email=author,
                since=_parse_datetime(since),
                until=_parse_datetime(until),
                work_hours_start=work_hours_start,
                work_hours_end=work_hours_end,
            )
            return APIResponse(success=True, data={"metrics": metrics.to_dict()})

        @app.get("/api/productivity/rhythm", response_model=APIResponse)
        async def get_work_rhythm(
            repo: str = Query("."),
            author: str | None = Query(None),
            since: str | None = Query(None),
            until: str | None = Query(None),
            config: str | None = Query(None),
        ) -> APIResponse:
            import json
            analyzer = ProductivityAnalyzer()
            if config:
                analyzer.config = _parse_productivity_config(json.loads(config))

            rhythm = analyzer.get_work_rhythm(
                repo_path=repo,
                author_email=author,
                since=_parse_datetime(since),
                until=_parse_datetime(until),
            )
            return APIResponse(success=True, data={"work_rhythm": rhythm.to_dict()})

        @app.get("/api/productivity/burnout", response_model=APIResponse)
        async def get_burnout_risk(
            repo: str = Query("."),
            author: str | None = Query(None),
            since: str | None = Query(None),
            until: str | None = Query(None),
            config: str | None = Query(None),
        ) -> APIResponse:
            import json
            analyzer = ProductivityAnalyzer()
            if config:
                analyzer.config = _parse_productivity_config(json.loads(config))

            risk = analyzer.get_burnout_risk(
                repo_path=repo,
                author_email=author,
                since=_parse_datetime(since),
                until=_parse_datetime(until),
            )
            return APIResponse(success=True, data={"burnout_risk": risk.to_dict()})

        @app.get("/api/productivity/active-days", response_model=APIResponse)
        async def get_active_days(
            repo: str = Query("."),
            author: str | None = Query(None),
            since: str | None = Query(None),
            until: str | None = Query(None),
        ) -> APIResponse:
            analyzer = ProductivityAnalyzer()
            active_days = analyzer.get_active_days(
                repo_path=repo,
                author_email=author,
                since=_parse_datetime(since),
                until=_parse_datetime(until),
            )
            return APIResponse(success=True, data={"active_days": [d.to_dict() for d in active_days]})

        @app.get("/api/productivity/timeseries", response_model=APIResponse)
        async def get_productivity_timeseries(
            repo: str = Query("."),
            author: str | None = Query(None),
            since: str | None = Query(None),
            until: str | None = Query(None),
            metric: str = Query("commits", pattern="^(commits|insertions|deletions|active_hours)$"),
        ) -> APIResponse:
            """Get time series data for productivity charts."""
            analyzer = ProductivityAnalyzer()
            active_days = analyzer.get_active_days(
                repo_path=repo,
                author_email=author,
                since=_parse_datetime(since),
                until=_parse_datetime(until),
            )

            data = [
                TimeSeriesData(
                    timestamp=d.date.isoformat(),
                    value=getattr(d, metric) if metric != "active_hours" else len(d.active_hours),
                    label=d.date.strftime("%Y-%m-%d"),
                )
                for d in active_days
            ]
            return APIResponse(success=True, data={"timeseries": [d.model_dump() for d in data]})

        @app.get("/api/productivity/heatmap", response_model=APIResponse)
        async def get_productivity_heatmap(
            repo: str = Query("."),
            author: str | None = Query(None),
            since: str | None = Query(None),
            until: str | None = Query(None),
        ) -> APIResponse:
            """Get heatmap data for calendar-style visualization."""
            analyzer = ProductivityAnalyzer()
            active_days = analyzer.get_active_days(
                repo_path=repo,
                author_email=author,
                since=_parse_datetime(since),
                until=_parse_datetime(until),
            )

            data = [
                HeatmapData(
                    date=d.date.isoformat()[:10],
                    value=d.commit_count,
                    label=f"{d.commit_count} commits",
                )
                for d in active_days
            ]
            return APIResponse(success=True, data={"heatmap": [d.model_dump() for d in data]})

        # ---- AI Code Classification Endpoints ----

        def _get_ai_classifier(model_path: str | None = None) -> AICodeClassifier:
            config = CodeBERTConfig()
            if model_path:
                config.model_path = model_path
            return AICodeClassifier(config)

        @app.post("/api/ai/classify", response_model=APIResponse)
        async def classify_code(
            code: str = Query(..., description="Code snippet to classify"),
            file: str = Query("unknown", description="File path"),
            start_line: int = Query(1, ge=1, description="Start line number"),
            end_line: int | None = Query(None, description="End line number"),
            model: str = Query("ensemble", pattern="^(codebert|heuristic|ensemble)$"),
            codebert_weight: float = Query(0.7, ge=0.0, le=1.0),
            model_path: str | None = Query(None, description="Path to fine-tuned model"),
        ) -> APIResponse:
            """Classify a code snippet using AI classifier."""
            classifier = _get_ai_classifier(model_path)

            if end_line is None:
                end_line = start_line + code.count("\n")

            event = EditEvent(
                file=Path(file),
                start_line=start_line,
                end_line=end_line,
                inserted_text=code,
                deleted_text="",
                timestamp=0,
                duration_ms=0,
                source_hint=None,
            )

            result = classifier.classify(event, model, codebert_weight)

            # Store result
            classifier.save_attributions([result])

            return APIResponse(success=True, data={"result": result.to_dict()})

        @app.post("/api/ai/classify-file", response_model=APIResponse)
        async def classify_file(
            file: str = Query(..., description="File path to classify"),
            model: str = Query("ensemble", pattern="^(codebert|heuristic|ensemble)$"),
            codebert_weight: float = Query(0.7, ge=0.0, le=1.0),
            model_path: str | None = Query(None, description="Path to fine-tuned model"),
        ) -> APIResponse:
            """Classify an entire file using AI classifier."""
            file_path = Path(file)
            if not file_path.exists():
                raise HTTPException(404, f"File not found: {file}")

            classifier = _get_ai_classifier(model_path)
            results = classifier.predict_file(file_path, model, codebert_weight)
            classifier.save_attributions(results)

            return APIResponse(success=True, data={"results": [r.to_dict() for r in results]})

        @app.post("/api/ai/train", response_model=APIResponse)
        async def train_classifier(
            data_dir: str = Query(..., description="Directory with training data"),
            epochs: int = Query(3, ge=1, le=100, help="Number of training epochs"),
            batch_size: int = Query(16, ge=1, le=128, help="Batch size"),
            model_name: str = Query("microsoft/codebert-base", help="Base model name"),
            model_path: str = Query(..., description="Path to save fine-tuned model"),
            learning_rate: float = Query(2e-5, gt=0, help="Learning rate"),
            max_length: int = Query(512, ge=128, le=2048, help="Max sequence length"),
        ) -> APIResponse:
            """Train CodeBERT classifier on labeled data."""
            config = CodeBERTConfig(
                model_name=model_name,
                learning_rate=learning_rate,
                max_length=max_length,
                model_path=model_path,
            )

            classifier = AICodeClassifier(config)

            try:
                metrics = classifier.train_classifier(
                    Path(data_dir),
                    epochs=epochs,
                    batch_size=batch_size,
                )
                return APIResponse(success=True, data={"metrics": metrics.to_dict()})
            except Exception as e:
                raise HTTPException(500, f"Training failed: {e}")

        @app.get("/api/ai/metrics", response_model=APIResponse)
        async def get_model_metrics(
            model_path: str = Query(..., description="Path to trained model"),
        ) -> APIResponse:
            """Get metrics for a trained model."""
            config = CodeBERTConfig(model_path=model_path)
            classifier = AICodeClassifier(config)
            metrics = classifier.get_model_metrics()

            if not metrics:
                raise HTTPException(404, "No metrics found for this model")

            return APIResponse(success=True, data={"metrics": metrics.to_dict()})

        # ---- WebSocket Endpoint ----

        if self.config.enable_websocket:
            @app.websocket("/ws")
            async def websocket_endpoint(websocket: WebSocket):
                # manager.connect() calls websocket.accept()
                await self.manager.connect(websocket)
                try:
                    while True:
                        data = await websocket.receive_text()
                        try:
                            msg = json.loads(data)
                            # Handle client messages (ping, subscribe, etc.)
                            if msg.get("type") == "ping":
                                await self.manager.send_personal(websocket, WebSocketMessage(
                                    type="pong", payload={"timestamp": datetime.now().isoformat()}
                                ))
                        except json.JSONDecodeError:
                            pass
                except WebSocketDisconnect:
                    await self.manager.disconnect(websocket)

        # ---- Frontend Serving ----

        frontend_dist = Path(__file__).parent.parent.parent / "dashboard" / "frontend" / "dist"

        @app.get("/")
        async def serve_index():
            index_file = frontend_dist / "index.html"
            if index_file.exists():
                return FileResponse(index_file)
            return {"message": "Frontend not built. Run `npm run build` in dashboard/frontend."}

        @app.get("/{path:path}")
        async def serve_static(path: str):
            file_path = frontend_dist / path
            if file_path.exists() and file_path.is_file():
                return FileResponse(file_path)
            index_file = frontend_dist / "index.html"
            if index_file.exists():
                return FileResponse(index_file)
            raise HTTPException(404, "Not found")

        return app

    async def start(self) -> None:
        """Start the dashboard server."""
        import uvicorn
        if self._running:
            logger.warning("Server already running")
            return

        self._running = True
        config = uvicorn.Config(
            self.app,
            host=self.config.host,
            port=self.config.port,
            log_level=self.config.log_level,
            loop="asyncio",
        )
        server = uvicorn.Server(config)
        self._server_task = asyncio.create_task(server.serve())
        logger.info(f"Dashboard server started on http://{self.config.host}:{self.config.port}")

    async def stop(self) -> None:
        """Stop the dashboard server."""
        if not self._running:
            return

        self._running = False
        if self._server_task:
            self._server_task.cancel()
            try:
                await self._server_task
            except asyncio.CancelledError:
                pass
        logger.info("Dashboard server stopped")

    def is_running(self) -> bool:
        return self._running


# ============================================================
# Module-level functions for CLI/IPC integration
# ============================================================

_dashboard_instance: DashboardBackend | None = None


async def start_dashboard_server(
    host: str = "0.0.0.0",
    port: int = 8080,
    cors_origins: list[str] | None = None,
    enable_websocket: bool = True,
    log_level: str = "info",
) -> dict[str, Any]:
    """Start the dashboard server."""
    global _dashboard_instance
    if _dashboard_instance and _dashboard_instance.is_running():
        return {"success": False, "error": "Server already running"}

    config = DashboardConfig(
        host=host,
        port=port,
        cors_origins=cors_origins or ["*"],
        enable_websocket=enable_websocket,
        log_level=log_level,
    )
    _dashboard_instance = DashboardBackend(config)
    await _dashboard_instance.start()
    return {"success": True, "url": f"http://{host}:{port}"}


async def stop_dashboard_server() -> dict[str, Any]:
    """Stop the dashboard server."""
    global _dashboard_instance
    if _dashboard_instance and _dashboard_instance.is_running():
        await _dashboard_instance.stop()
        return {"success": True}
    return {"success": False, "error": "Server not running"}


def get_dashboard_status() -> dict[str, Any]:
    """Get dashboard server status."""
    global _dashboard_instance
    if _dashboard_instance:
        return {"running": _dashboard_instance.is_running(), "config": _dashboard_instance.config.to_dict()}
    return {"running": False, "config": None}