"""Stdio-based IPC server for VS Code extension communication."""

from __future__ import annotations

import asyncio
import json
import sys
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

from .models import (
    Attribution,
    AttributionLabel,
    ProvenanceHeader,
    ProvenanceRegion,
    ProductivityMetrics,
    WorkRhythm,
    BurnoutRisk,
    ActiveDay,
)
from .store import Store
from .dashboard_backend import start_dashboard_server, stop_dashboard_server, get_dashboard_status
from .classifier import Classifier, ClassifierConfig, EditEvent
from .header import HeaderWriter
from .llm_classifier import LLMClassifier
from .ai_code_classifier import AICodeClassifier, CodeBERTConfig, create_ai_classifier
from .git_analytics import GitAnalytics
from .anomaly_detector import AnomalyDetector, AnomalyConfig
from .nlp_analyzer import NLPAnalyzer
from .productivity_analyzer import ProductivityAnalyzer, ProductivityConfig
from .github_integration import (
    GitHubAuth,
    GitHubAuthType,
    GitHubClient,
    GitHubClientSync,
    CollectionJob,
    CollectionStatus,
)


@dataclass
class Request:
    """Incoming request from extension."""
    id: int
    method: str
    params: dict[str, Any]


@dataclass
class Response:
    """Outgoing response to extension."""
    id: int
    result: Any | None = None
    error: str | None = None

    def to_json(self) -> str:
        if self.error:
            return json.dumps({"jsonrpc": "2.0", "id": self.id, "error": {"message": self.error}})
        return json.dumps({"jsonrpc": "2.0", "id": self.id, "result": self.result})


class IPCServer:
    """JSON-RPC 2.0 over stdio."""

    def __init__(self, llm_classifier: LLMClassifier | None = None, ai_classifier: AICodeClassifier | None = None):
        self.store = Store()
        self.classifier = Classifier()
        self.llm_classifier = llm_classifier
        self.ai_classifier = ai_classifier or AICodeClassifier()
        self.writer = HeaderWriter(enabled=True)
        self._request_id = 0

    async def run(self) -> None:
        """Main event loop reading from stdin, writing to stdout."""
        reader = asyncio.StreamReader()
        protocol = asyncio.StreamReaderProtocol(reader)
        await asyncio.get_event_loop().connect_read_pipe(lambda: protocol, sys.stdin)

        writer_transport, writer_protocol = await asyncio.get_event_loop().connect_write_pipe(
            asyncio.streams.FlowControlMixin, sys.stdout
        )
        writer = asyncio.StreamWriter(writer_transport, writer_protocol, reader, asyncio.get_event_loop())

        try:
            while True:
                line_bytes = await reader.readline()
                if not line_bytes:
                    break
                line = line_bytes.decode().strip()
                if not line:
                    continue

                try:
                    request = json.loads(line)
                    response = await self.handle_request(request)
                    writer.write((response.to_json() + "\n").encode())
                    await writer.drain()
                except json.JSONDecodeError:
                    err = Response(id=-1, error="Invalid JSON")
                    writer.write((err.to_json() + "\n").encode())
                    await writer.drain()
        finally:
            writer.close()
            # wait_closed() can hang on stdio pipes; skip for clean shutdown
            try:
                await asyncio.wait_for(writer.wait_closed(), timeout=1.0)
            except (asyncio.TimeoutError, RuntimeError):
                pass

    async def handle_request(self, request: dict[str, Any]) -> Response:
        req_id = request.get("id", -1)
        method = request.get("method", "")
        params = request.get("params", {})

        try:
            if method == "classify":
                result = await self.handle_classify(params)
            elif method == "get_ratio":
                result = await self.handle_get_ratio(params)
            elif method == "write_header":
                result = await self.handle_write_header(params)
            elif method == "remove_header":
                result = await self.handle_remove_header(params)
            elif method == "read_header":
                result = await self.handle_read_header(params)
            elif method == "get_status":
                result = await self.handle_get_status(params)
            elif method == "get_attributions":
                result = await self.handle_get_attributions(params)
            elif method == "fetch_git_history":
                result = await self.handle_fetch_git_history(params)
            elif method == "get_commit_frequency":
                result = await self.handle_get_commit_frequency(params)
            elif method == "get_author_stats":
                result = await self.handle_get_author_stats(params)
            elif method == "get_code_changes":
                result = await self.handle_get_code_changes(params)
            elif method == "get_repo_stats":
                result = await self.handle_get_repo_stats(params)
            elif method == "detect_anomalies":
                result = await self.handle_detect_anomalies(params)
            elif method == "get_anomaly_summary":
                result = await self.handle_get_anomaly_summary(params)
            elif method == "get_anomalies_for_author":
                result = await self.handle_get_anomalies_for_author(params)
            elif method == "analyze_commit_messages":
                result = await self.handle_analyze_commit_messages(params)
            elif method == "get_topics":
                result = await self.handle_get_topics(params)
            elif method == "get_sentiment_timeline":
                result = await self.handle_get_sentiment_timeline(params)
            elif method == "get_topic_drift":
                result = await self.handle_get_topic_drift(params)
            elif method == "get_keyword_trends":
                result = await self.handle_get_keyword_trends(params)
            elif method == "get_productivity_metrics":
                result = await self.handle_get_productivity_metrics(params)
            elif method == "get_work_rhythm":
                result = await self.handle_get_work_rhythm(params)
            elif method == "get_burnout_risk":
                result = await self.handle_get_burnout_risk(params)
            elif method == "get_active_days":
                result = await self.handle_get_active_days(params)
            elif method == "classify_code_bert":
                result = await self.handle_classify_code_bert(params)
            elif method == "train_classifier":
                result = await self.handle_train_classifier(params)
            elif method == "get_model_metrics":
                result = await self.handle_get_model_metrics(params)
            elif method == "predict_file":
                result = await self.handle_predict_file(params)
            elif method == "start_dashboard":
                result = await self.handle_start_dashboard(params)
            elif method == "stop_dashboard":
                result = await self.handle_stop_dashboard(params)
            elif method == "get_dashboard_status":
                result = await self.handle_get_dashboard_status(params)
            # GitHub Integration handlers
            elif method == "auth_github":
                result = await self.handle_auth_github(params)
            elif method == "test_github_connection":
                result = await self.handle_test_github_connection(params)
            elif method == "collect_github_repo":
                result = await self.handle_collect_github_repo(params)
            elif method == "get_github_rate_limit":
                result = await self.handle_get_github_rate_limit(params)
            elif method == "cancel_github_collection":
                result = await self.handle_cancel_github_collection(params)
            elif method == "list_github_repos":
                result = await self.handle_list_github_repos(params)
            elif method == "get_github_repo":
                result = await self.handle_get_github_repo(params)
            elif method == "ping":
                result = {"status": "ok"}
            else:
                return Response(id=req_id, error=f"Unknown method: {method}")

            return Response(id=req_id, result=result)

        except Exception as e:
            return Response(id=req_id, error=str(e))

    async def handle_classify(self, params: dict[str, Any]) -> dict[str, Any]:
        """Classify edit events."""
        events_data = params.get("events", [])
        events = []

        for e in events_data:
            events.append(EditEvent(
                file=Path(e["file"]),
                start_line=e["start_line"],
                end_line=e["end_line"],
                inserted_text=e.get("inserted_text", ""),
                deleted_text=e.get("deleted_text", ""),
                timestamp=e["timestamp"],
                duration_ms=e["duration_ms"],
                source_hint=e.get("source_hint"),
            ))

        # Use LLM classifier if available, otherwise fallback to heuristic
        if self.llm_classifier and self.llm_classifier.enabled:
            attributions = await self.llm_classifier.classify_batch(events)
        else:
            attributions = self.classifier.classify_batch(events)

        for attr in attributions:
            self.store.add(attr)

        return {"attributions": [a.to_dict() for a in attributions]}

    async def handle_get_ratio(self, params: dict[str, Any]) -> dict[str, Any]:
        """Get H/AI ratio for a file or globally."""
        file = params.get("file")
        if file:
            human, ai = self.store.get_ratio(Path(file))
        else:
            human, ai = self.store.get_ratio()

        total = human + ai
        pct = (human / total * 100) if total > 0 else 0
        return {"human": human, "ai": ai, "total": total, "human_pct": pct}

    async def handle_get_attributions(self, params: dict[str, Any]) -> dict[str, Any]:
        """Get all attributions for a file."""
        file = params.get("file")
        if not file:
            return {"attributions": []}

        attrs = self.store.get_for_file(Path(file))
        return {"attributions": [a.to_dict() for a in attrs]}

    async def handle_write_header(self, params: dict[str, Any]) -> dict[str, Any]:
        """Write provenance header to a file."""
        file = Path(params["file"])
        attrs = self.store.get_for_file(file)

        if not attrs:
            return {"success": False, "error": "No attribution data for file"}

        regions = self.classifier.to_provenance_regions(attrs)
        header = ProvenanceHeader(regions=regions)

        success = self.writer.write_header(file, header)
        return {"success": success}

    async def handle_remove_header(self, params: dict[str, Any]) -> dict[str, Any]:
        """Remove provenance header from a file."""
        file = Path(params["file"])
        success = self.writer.remove_header(file)
        return {"success": success}

    async def handle_read_header(self, params: dict[str, Any]) -> dict[str, Any]:
        """Read provenance header from a file."""
        file = Path(params["file"])
        header = HeaderParser.parse_file(file)
        if header:
            return {"header": {
                "version": header.version,
                "regions": [r.to_dict() for r in header.regions],
                "used_by": header.used_by,
                "rules": header.rules,
                "updated_at": header.updated_at.isoformat(),
            }}
        return {"header": None}

    async def handle_get_status(self, params: dict[str, Any]) -> dict[str, Any]:
        """Get overall status."""
        all_attrs = self.store.get_all()
        human, ai = self.store.get_ratio()

        by_label: dict[str, int] = {}
        for attr in all_attrs:
            by_label[attr.label.value] = by_label.get(attr.label.value, 0) + len(attr)

        return {
            "total_files": len(set(str(a.file) for a in all_attrs)),
            "total_attributions": len(all_attrs),
            "human_lines": human,
            "ai_lines": ai,
            "by_label": by_label,
        }

    # Git analytics handlers
    def _parse_datetime(self, value: str | None) -> datetime | None:
        if not value:
            return None
        try:
            return datetime.fromisoformat(value.replace("Z", "+00:00"))
        except Exception:
            return None

    def _get_analytics(self, params: dict[str, Any]) -> GitAnalytics:
        repo_path = params.get("repo", ".")
        return GitAnalytics(repo_path)

    async def handle_fetch_git_history(self, params: dict[str, Any]) -> dict[str, Any]:
        """Fetch git commit history."""
        analytics = self._get_analytics(params)
        since = self._parse_datetime(params.get("since"))
        until = self._parse_datetime(params.get("until"))
        author = params.get("author")
        max_count = params.get("max_count")

        commits = analytics.fetch_git_history(since=since, until=until, author=author, max_count=max_count)

        # Store commits in database
        if commits:
            self.store.add_git_commits_batch(commits)

        return {"commits": [c.to_dict() for c in commits]}

    async def handle_get_commit_frequency(self, params: dict[str, Any]) -> dict[str, Any]:
        """Get commit frequency statistics."""
        analytics = self._get_analytics(params)
        since = self._parse_datetime(params.get("since"))
        until = self._parse_datetime(params.get("until"))
        author = params.get("author")

        commits = analytics.fetch_git_history(since=since, until=until, author=author)
        freq = analytics.get_commit_frequency(commits)

        return {"frequency": freq.to_dict()}

    async def handle_get_author_stats(self, params: dict[str, Any]) -> dict[str, Any]:
        """Get per-author statistics."""
        analytics = self._get_analytics(params)
        since = self._parse_datetime(params.get("since"))
        until = self._parse_datetime(params.get("until"))
        author = params.get("author")

        commits = analytics.fetch_git_history(since=since, until=until, author=author)
        authors = analytics.get_author_stats(commits)

        return {"authors": [a.to_dict() for a in authors]}

    async def handle_get_code_changes(self, params: dict[str, Any]) -> dict[str, Any]:
        """Get code change statistics."""
        analytics = self._get_analytics(params)
        since = self._parse_datetime(params.get("since"))
        until = self._parse_datetime(params.get("until"))
        author = params.get("author")

        commits = analytics.fetch_git_history(since=since, until=until, author=author)
        changes = analytics.get_code_changes(commits)

        return {"code_changes": changes.to_dict()}

    async def handle_get_repo_stats(self, params: dict[str, Any]) -> dict[str, Any]:
        """Get complete repository statistics."""
        analytics = self._get_analytics(params)
        since = self._parse_datetime(params.get("since"))
        until = self._parse_datetime(params.get("until"))
        author = params.get("author")

        stats = analytics.get_repo_stats(since=since, until=until, author=author)
        return {"repo_stats": stats.to_dict()}

    # Anomaly detection handlers
    async def handle_detect_anomalies(self, params: dict[str, Any]) -> dict[str, Any]:
        """Run anomaly detection on a repository."""
        repo_path = params.get("repo", ".")
        since = self._parse_datetime(params.get("since"))
        until = self._parse_datetime(params.get("until"))
        author = params.get("author")

        # Parse config
        config_data = params.get("config", {})
        config = AnomalyConfig(
            contamination=config_data.get("contamination", 0.1),
            window_days=config_data.get("window_days", 7),
            late_night_hour=config_data.get("late_night_hour", 22),
            burst_threshold=config_data.get("burst_threshold", 5.0),
            gap_threshold_days=config_data.get("gap_threshold_days", 14.0),
            n_estimators=config_data.get("n_estimators", 100),
            min_commits=config_data.get("min_commits", 10),
        )

        detector = AnomalyDetector(config)
        result = detector.detect_anomalies(repo_path, since=since, until=until, author_email=author)

        # Persist result
        self.store.add_anomaly_result(result)

        return {"result": result.to_dict()}

    async def handle_get_anomaly_summary(self, params: dict[str, Any]) -> dict[str, Any]:
        """Get anomaly summary for a repository."""
        repo_path = params.get("repo", ".")
        result = self.store.get_latest_anomaly_result(repo_path)

        if not result:
            return {"summary": {"message": "No anomaly analysis found. Run detect_anomalies first."}}

        detector = AnomalyDetector()
        summary = detector.get_anomaly_summary(result)
        return {"summary": summary}

    async def handle_get_anomalies_for_author(self, params: dict[str, Any]) -> dict[str, Any]:
        """Get anomalies for a specific author."""
        repo_path = params.get("repo", ".")
        author_email = params.get("author_email")

        if not author_email:
            return {"error": "author_email parameter required"}

        result = self.store.get_latest_anomaly_result(repo_path)
        if not result:
            return {"error": "No anomaly analysis found. Run detect_anomalies first."}

        detector = AnomalyDetector()
        author_anomalies = detector.get_anomalies_for_author(result, author_email)
        return {"anomalies": author_anomalies}

    # NLP analysis handlers
    async def handle_analyze_commit_messages(self, params: dict[str, Any]) -> dict[str, Any]:
        """Analyze commit messages with NLP."""
        repo_path = params.get("repo", ".")
        since = self._parse_datetime(params.get("since"))
        until = self._parse_datetime(params.get("until"))
        author = params.get("author")
        method = params.get("method", "auto")

        analyzer = NLPAnalyzer()
        result = analyzer.analyze_commit_messages(repo_path, since=since, until=until, author_email=author, method=method)

        return result

    async def handle_get_topics(self, params: dict[str, Any]) -> dict[str, Any]:
        """Get topic models for a repository."""
        repo_path = params.get("repo", ".")
        since = self._parse_datetime(params.get("since"))
        until = self._parse_datetime(params.get("until"))
        author = params.get("author")
        num_topics = params.get("num_topics")

        analyzer = NLPAnalyzer()
        if num_topics:
            from .nlp_analyzer import NLPAnalyzerConfig
            config = NLPAnalyzerConfig(num_topics=num_topics)
            analyzer = NLPAnalyzer(config)

        topics = analyzer.get_topics(repo_path, since=since, until=until, author_email=author)
        return {"topics": [t.to_dict() for t in topics]}

    async def handle_get_sentiment_timeline(self, params: dict[str, Any]) -> dict[str, Any]:
        """Get sentiment timeline over time windows."""
        repo_path = params.get("repo", ".")
        since = self._parse_datetime(params.get("since"))
        until = self._parse_datetime(params.get("until"))
        author = params.get("author")
        window_days = params.get("window_days")

        analyzer = NLPAnalyzer()
        timeline = analyzer.get_sentiment_timeline(repo_path, since=since, until=until, author_email=author, window_days=window_days)

        return {"timeline": timeline}

    async def handle_get_topic_drift(self, params: dict[str, Any]) -> dict[str, Any]:
        """Analyze topic drift over time windows."""
        repo_path = params.get("repo", ".")
        since = self._parse_datetime(params.get("since"))
        until = self._parse_datetime(params.get("until"))
        author = params.get("author")
        window_days = params.get("window_days")
        num_topics = params.get("num_topics")

        analyzer = NLPAnalyzer()
        if num_topics:
            from .nlp_analyzer import NLPAnalyzerConfig
            config = NLPAnalyzerConfig(num_topics=num_topics)
            analyzer = NLPAnalyzer(config)

        drifts = analyzer.get_topic_drift(repo_path, since=since, until=until, author_email=author, window_days=window_days, num_topics=num_topics)
        return {"drifts": [d.to_dict() for d in drifts]}

    async def handle_get_keyword_trends(self, params: dict[str, Any]) -> dict[str, Any]:
        """Get trending keywords over time."""
        repo_path = params.get("repo", ".")
        since = self._parse_datetime(params.get("since"))
        until = self._parse_datetime(params.get("until"))
        author = params.get("author")
        window_days = params.get("window_days")
        top_n = params.get("top_n")

        analyzer = NLPAnalyzer()
        trends = analyzer.get_keyword_trends(repo_path, since=since, until=until, author_email=author, window_days=window_days, top_n=top_n)
        return {"trends": [t.to_dict() for t in trends]}

    # Productivity analysis handlers
    def _get_productivity_analyzer(self, params: dict[str, Any]) -> ProductivityAnalyzer:
        repo_path = params.get("repo", ".")
        return ProductivityAnalyzer()

    def _parse_productivity_config(self, params: dict[str, Any]) -> ProductivityConfig:
        config_data = params.get("config", {})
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

    async def handle_get_productivity_metrics(self, params: dict[str, Any]) -> dict[str, Any]:
        """Get complete productivity metrics for an author/repository."""
        repo_path = params.get("repo", ".")
        author = params.get("author")
        since = self._parse_datetime(params.get("since"))
        until = self._parse_datetime(params.get("until"))
        work_hours_start = params.get("work_hours_start")
        work_hours_end = params.get("work_hours_end")

        analyzer = self._get_productivity_analyzer(params)
        # Apply config if provided
        if params.get("config"):
            analyzer.config = self._parse_productivity_config(params)

        metrics = analyzer.analyze(
            repo_path=repo_path,
            author_email=author,
            since=since,
            until=until,
            work_hours_start=work_hours_start,
            work_hours_end=work_hours_end,
        )

        return {"metrics": metrics.to_dict()}

    async def handle_get_work_rhythm(self, params: dict[str, Any]) -> dict[str, Any]:
        """Get work rhythm metrics."""
        repo_path = params.get("repo", ".")
        author = params.get("author")
        since = self._parse_datetime(params.get("since"))
        until = self._parse_datetime(params.get("until"))

        analyzer = self._get_productivity_analyzer(params)
        if params.get("config"):
            analyzer.config = self._parse_productivity_config(params)

        rhythm = analyzer.get_work_rhythm(
            repo_path=repo_path,
            author_email=author,
            since=since,
            until=until,
        )

        return {"work_rhythm": rhythm.to_dict()}

    async def handle_get_burnout_risk(self, params: dict[str, Any]) -> dict[str, Any]:
        """Get burnout risk assessment."""
        repo_path = params.get("repo", ".")
        author = params.get("author")
        since = self._parse_datetime(params.get("since"))
        until = self._parse_datetime(params.get("until"))

        analyzer = self._get_productivity_analyzer(params)
        if params.get("config"):
            analyzer.config = self._parse_productivity_config(params)

        risk = analyzer.get_burnout_risk(
            repo_path=repo_path,
            author_email=author,
            since=since,
            until=until,
        )

        return {"burnout_risk": risk.to_dict()}

    async def handle_get_active_days(self, params: dict[str, Any]) -> dict[str, Any]:
        """Get active days list."""
        repo_path = params.get("repo", ".")
        author = params.get("author")
        since = self._parse_datetime(params.get("since"))
        until = self._parse_datetime(params.get("until"))

        analyzer = self._get_productivity_analyzer(params)
        active_days = analyzer.get_active_days(
            repo_path=repo_path,
            author_email=author,
            since=since,
            until=until,
        )

        return {"active_days": [d.to_dict() for d in active_days]}

    async def handle_classify_code_bert(self, params: dict[str, Any]) -> dict[str, Any]:
        """Classify code using CodeBERT model."""
        events_data = params.get("events", [])
        model = params.get("model", "ensemble")
        codebert_weight = params.get("codebert_weight", 0.7)

        events = []
        for e in events_data:
            events.append(EditEvent(
                file=Path(e["file"]),
                start_line=e["start_line"],
                end_line=e["end_line"],
                inserted_text=e.get("inserted_text", ""),
                deleted_text=e.get("deleted_text", ""),
                timestamp=e["timestamp"],
                duration_ms=e["duration_ms"],
                source_hint=e.get("source_hint"),
            ))

        results = self.ai_classifier.classify_batch(events, model, codebert_weight)

        # Store results
        self.ai_classifier.save_attributions(results)

        return {"results": [r.to_dict() for r in results]}

    async def handle_train_classifier(self, params: dict[str, Any]) -> dict[str, Any]:
        """Train the CodeBERT classifier."""
        data_dir = Path(params.get("data_dir", ""))
        epochs = params.get("epochs", 3)
        batch_size = params.get("batch_size", 16)

        if not data_dir.exists():
            return {"error": f"Data directory not found: {data_dir}"}

        try:
            metrics = self.ai_classifier.train_classifier(data_dir, epochs, batch_size)
            return {"metrics": metrics.to_dict()}
        except Exception as e:
            return {"error": str(e)}

    async def handle_get_model_metrics(self, params: dict[str, Any]) -> dict[str, Any]:
        """Get model metrics."""
        metrics = self.ai_classifier.get_model_metrics()
        if metrics:
            return {"metrics": metrics.to_dict()}
        return {"metrics": None}

    async def handle_predict_file(self, params: dict[str, Any]) -> dict[str, Any]:
        """Predict attributions for an entire file."""
        file_path = Path(params["file"])
        model = params.get("model", "ensemble")
        codebert_weight = params.get("codebert_weight", 0.7)

        if not file_path.exists():
            return {"error": f"File not found: {file_path}"}

        results = self.ai_classifier.predict_file(file_path, model, codebert_weight)
        self.ai_classifier.save_attributions(results)

        return {"results": [r.to_dict() for r in results]}

    async def handle_start_dashboard(self, params: dict[str, Any]) -> dict[str, Any]:
        """Start the dashboard server."""
        return await start_dashboard_server(
            host=params.get("host", "0.0.0.0"),
            port=params.get("port", 8080),
            cors_origins=params.get("cors_origins"),
            enable_websocket=params.get("enable_websocket", True),
            log_level=params.get("log_level", "info"),
        )

    async def handle_stop_dashboard(self, params: dict[str, Any]) -> dict[str, Any]:
        """Stop the dashboard server."""
        return await stop_dashboard_server()

    async def handle_get_dashboard_status(self, params: dict[str, Any]) -> dict[str, Any]:
        """Get dashboard server status."""
        return get_dashboard_status()

    # GitHub Integration handlers
    def _parse_datetime(self, value: str | None) -> datetime | None:
        if not value:
            return None
        try:
            return datetime.fromisoformat(value.replace("Z", "+00:00"))
        except Exception:
            return None

    async def handle_auth_github(self, params: dict[str, Any]) -> dict[str, Any]:
        """Configure GitHub authentication."""
        auth_type = params.get("auth_type", "pat")
        token = params.get("token")
        token_env = params.get("token_env", "GITHUB_TOKEN")

        auth = GitHubAuth(
            auth_type=GitHubAuthType(auth_type),
            token=token,
            token_env=token_env,
        )

        # Store in environment for persistence
        if token:
            import os
            os.environ[token_env] = token

        # Test the auth
        async with GitHubClient(auth) as client:
            result = await client.test_connection()

        return {
            "success": result.get("success", False),
            "user": result.get("user"),
            "user_id": result.get("user_id"),
            "error": result.get("error"),
        }

    async def handle_test_github_connection(self, params: dict[str, Any]) -> dict[str, Any]:
        """Test GitHub API connection with current auth."""
        token = params.get("token")
        token_env = params.get("token_env", "GITHUB_TOKEN")

        auth = GitHubAuth(token=token, token_env=token_env)

        async with GitHubClient(auth) as client:
            result = await client.test_connection()

        return result

    async def handle_get_github_rate_limit(self, params: dict[str, Any]) -> dict[str, Any]:
        """Get current GitHub API rate limit status."""
        token = params.get("token")
        token_env = params.get("token_env", "GITHUB_TOKEN")

        auth = GitHubAuth(token=token, token_env=token_env)

        async with GitHubClient(auth) as client:
            # Make a test request to get rate limit headers
            await client.get("rate_limit", use_cache=False)
            rate_limit = client.get_rate_limit()

        if rate_limit:
            return {"rate_limit": rate_limit.to_dict()}
        return {"rate_limit": None, "error": "No rate limit data available"}

    async def handle_list_github_repos(self, params: dict[str, Any]) -> dict[str, Any]:
        """List repositories for authenticated user or organization."""
        token = params.get("token")
        token_env = params.get("token_env", "GITHUB_TOKEN")
        owner = params.get("owner")  # None for authenticated user
        per_page = params.get("per_page", 30)
        page = params.get("page", 1)

        auth = GitHubAuth(token=token, token_env=token_env)

        async with GitHubClient(auth) as client:
            repos = await client.list_repos(owner, per_page, page)

        return {"repos": [r.to_dict() for r in repos]}

    async def handle_get_github_repo(self, params: dict[str, Any]) -> dict[str, Any]:
        """Get repository metadata."""
        token = params.get("token")
        token_env = params.get("token_env", "GITHUB_TOKEN")
        owner = params.get("owner")
        name = params.get("name")

        if not owner or not name:
            return {"error": "owner and name parameters required"}

        auth = GitHubAuth(token=token, token_env=token_env)

        async with GitHubClient(auth) as client:
            try:
                repo = await client.get_repo(owner, name)
                return {"repo": repo.to_dict()}
            except Exception as e:
                return {"error": str(e)}

    async def handle_collect_github_repo(self, params: dict[str, Any]) -> dict[str, Any]:
        """Collect data from a GitHub repository."""
        token = params.get("token")
        token_env = params.get("token_env", "GITHUB_TOKEN")
        owner = params.get("owner")
        name = params.get("name")
        since_str = params.get("since")
        until_str = params.get("until")
        data_types = params.get("data_types", ["commits", "prs", "issues", "reviews"])

        if not owner or not name:
            return {"error": "owner and name parameters required"}

        since = self._parse_datetime(since_str)
        until = self._parse_datetime(until_str)

        auth = GitHubAuth(token=token, token_env=token_env)

        async with GitHubClient(auth) as client:
            try:
                result = await client.collect_repo_data(
                    owner=owner,
                    name=name,
                    since=since,
                    until=until,
                    data_types=data_types,
                )
                return {"success": True, "data": result}
            except Exception as e:
                return {"success": False, "error": str(e)}

    async def handle_cancel_github_collection(self, params: dict[str, Any]) -> dict[str, Any]:
        """Cancel a running collection job (not implemented - sync operation)."""
        # For async version, we'd need job tracking. For now, return not implemented.
        return {"success": False, "error": "Cancellation not implemented for sync operations"}


# Import here to avoid circular
from .header import HeaderParser
