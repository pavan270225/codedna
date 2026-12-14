"""Tests for NLP analysis module (comprehensive coverage)."""

from __future__ import annotations

from datetime import datetime, timedelta
from pathlib import Path

import pytest

from codedna.nlp_analyzer import (
    NLPAnalyzer,
    NLPAnalyzerConfig,
    SentimentScore,
    CommitMessageAnalysis,
    TopicModel,
    TopicDrift,
    KeywordTrend,
    analyze_commit_messages,
)
from codedna.models import SentimentScore as ModelSentimentScore


class TestSentimentScore:
    """Tests for SentimentScore dataclass."""

    def test_to_dict(self) -> None:
        score = SentimentScore(compound=0.5, positive=0.3, neutral=0.5, negative=0.2)
        d = score.to_dict()
        assert d["compound"] == 0.5
        assert d["positive"] == 0.3
        assert d["neutral"] == 0.5
        assert d["negative"] == 0.2

    def test_from_dict(self) -> None:
        data = {"compound": -0.3, "positive": 0.1, "neutral": 0.7, "negative": 0.2}
        score = SentimentScore.from_dict(data)
        assert score.compound == -0.3
        assert score.label == "negative"

    def test_label_positive(self) -> None:
        score = SentimentScore(compound=0.1, positive=0.4, neutral=0.4, negative=0.2)
        assert score.label == "positive"

    def test_label_negative(self) -> None:
        score = SentimentScore(compound=-0.1, positive=0.2, neutral=0.4, negative=0.4)
        assert score.label == "negative"

    def test_label_neutral(self) -> None:
        score = SentimentScore(compound=0.0, positive=0.3, neutral=0.4, negative=0.3)
        assert score.label == "neutral"


class TestCommitMessageAnalysis:
    """Tests for CommitMessageAnalysis dataclass."""

    def test_to_from_dict(self) -> None:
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


class TestTopicModel:
    """Tests for TopicModel dataclass."""

    def test_to_from_dict(self) -> None:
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


class TestTopicDrift:
    """Tests for TopicDrift dataclass."""

    def test_to_from_dict(self) -> None:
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


class TestKeywordTrend:
    """Tests for KeywordTrend dataclass."""

    def test_to_from_dict(self) -> None:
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


class TestNLPAnalyzerConfig:
    """Tests for NLPAnalyzerConfig dataclass."""

    def test_defaults(self) -> None:
        cfg = NLPAnalyzerConfig()
        assert cfg.num_topics == 10
        assert cfg.min_topic_size == 5
        assert cfg.vader_enabled is True
        assert cfg.top_keywords_per_topic == 10
        assert cfg.window_days == 30


class TestNLPAnalyzer:
    """Tests for NLPAnalyzer class."""

    def setup_method(self) -> None:
        self.analyzer = NLPAnalyzer()

    def test_analyze_sentiment_positive(self) -> None:
        score = self.analyzer.analyze_sentiment("Add amazing new feature that improves performance")
        assert score.compound > 0
        assert score.label == "positive"

    def test_analyze_sentiment_negative(self) -> None:
        score = self.analyzer.analyze_sentiment("Fix critical bug that crashes the application")
        assert score.compound < 0
        assert score.label == "negative"

    def test_analyze_sentiment_neutral(self) -> None:
        score = self.analyzer.analyze_sentiment("Update documentation")
        assert -0.5 <= score.compound <= 0.5

    def test_extract_keywords_empty(self) -> None:
        keywords = self.analyzer.extract_keywords([])
        assert keywords == []

    def test_extract_keywords_basic(self) -> None:
        texts = [
            "Fix bug in login module",
            "Fix authentication error",
            "Fix login timeout issue",
        ]
        keywords = self.analyzer.extract_keywords(texts, top_n=5)
        assert "fix" in keywords or "login" in keywords or "bug" in keywords

    def test_extract_keywords_stopwords_filtered(self) -> None:
        texts = ["the and or but fix the bug in the code"]
        keywords = self.analyzer.extract_keywords(texts, top_n=5)
        assert "the" not in keywords
        assert "and" not in keywords
        assert "or" not in keywords
        assert "but" not in keywords
        assert "in" not in keywords

    def test_analyze_commit_messages_empty(self) -> None:
        import tempfile
        import subprocess

        with tempfile.TemporaryDirectory() as tmpdir:
            repo_path = Path(tmpdir)
            subprocess.run(["git", "init"], cwd=repo_path, capture_output=True)
            subprocess.run(["git", "config", "user.email", "test@test.com"], cwd=repo_path, capture_output=True)
            subprocess.run(["git", "config", "user.name", "Test User"], cwd=repo_path, capture_output=True)

            test_file = repo_path / "test.py"
            test_file.write_text("print('hello')")
            subprocess.run(["git", "add", "test.py"], cwd=repo_path, capture_output=True)
            subprocess.run(["git", "commit", "-m", "Initial commit"], cwd=repo_path, capture_output=True)

            result = self.analyzer.analyze_commit_messages(repo_path)
            assert result["summary"]["total_commits"] == 1
            assert len(result["analyses"]) == 1
            assert result["analyses"][0]["commit_sha"] is not None

    def test_get_topics_basic(self) -> None:
        import tempfile
        import subprocess

        with tempfile.TemporaryDirectory() as tmpdir:
            repo_path = Path(tmpdir)
            subprocess.run(["git", "init"], cwd=repo_path, capture_output=True)
            subprocess.run(["git", "config", "user.email", "test@test.com"], cwd=repo_path, capture_output=True)
            subprocess.run(["git", "config", "user.name", "Test User"], cwd=repo_path, capture_output=True)

            for i, msg in enumerate(["Fix login bug", "Add user feature", "Refactor auth module", "Update docs"]):
                test_file = repo_path / f"file{i}.py"
                test_file.write_text(f"# {msg}")
                subprocess.run(["git", "add", f"file{i}.py"], cwd=repo_path, capture_output=True)
                subprocess.run(["git", "commit", "-m", msg], cwd=repo_path, capture_output=True)

            topics = self.analyzer.get_topics(repo_path, num_topics=3)
            assert len(topics) <= 3
            for t in topics:
                assert t.topic_id >= 0
                assert t.commit_count > 0
                assert len(t.keywords) > 0

    def test_get_sentiment_timeline(self) -> None:
        import tempfile
        import subprocess

        with tempfile.TemporaryDirectory() as tmpdir:
            repo_path = Path(tmpdir)
            subprocess.run(["git", "init"], cwd=repo_path, capture_output=True)
            subprocess.run(["git", "config", "user.email", "test@test.com"], cwd=repo_path, capture_output=True)
            subprocess.run(["git", "config", "user.name", "Test User"], cwd=repo_path, capture_output=True)

            for i, msg in enumerate(["Fix bug", "Add feature", "Refactor code"]):
                test_file = repo_path / f"file{i}.py"
                test_file.write_text(f"# {msg}")
                subprocess.run(["git", "add", f"file{i}.py"], cwd=repo_path, capture_output=True)
                subprocess.run(["git", "commit", "-m", msg], cwd=repo_path, capture_output=True)

            timeline = self.analyzer.get_sentiment_timeline(repo_path, window_days=7)
            assert isinstance(timeline, list)
            if timeline:
                assert "window_start" in timeline[0]
                assert "window_end" in timeline[0]
                assert "avg_sentiment" in timeline[0]
                assert "commit_count" in timeline[0]

    def test_get_topic_drift(self) -> None:
        import tempfile
        import subprocess

        with tempfile.TemporaryDirectory() as tmpdir:
            repo_path = Path(tmpdir)
            subprocess.run(["git", "init"], cwd=repo_path, capture_output=True)
            subprocess.run(["git", "config", "user.email", "test@test.com"], cwd=repo_path, capture_output=True)
            subprocess.run(["git", "config", "user.name", "Test User"], cwd=repo_path, capture_output=True)

            msgs = [
                "Fix login bug",
                "Fix auth error",
                "Add user dashboard",
                "Add admin panel",
                "Refactor auth module",
                "Update documentation",
            ]
            for i, msg in enumerate(msgs):
                test_file = repo_path / f"file{i}.py"
                test_file.write_text(f"# {msg}")
                subprocess.run(["git", "add", f"file{i}.py"], cwd=repo_path, capture_output=True)
                subprocess.run(["git", "commit", "-m", msg], cwd=repo_path, capture_output=True)

            drifts = self.analyzer.get_topic_drift(repo_path, window_days=7, num_topics=3)
            assert isinstance(drifts, list)
            for d in drifts:
                assert d.topic_id >= 0
                assert len(d.windows) > 0

    def test_get_keyword_trends(self) -> None:
        import tempfile
        import subprocess

        with tempfile.TemporaryDirectory() as tmpdir:
            repo_path = Path(tmpdir)
            subprocess.run(["git", "init"], cwd=repo_path, capture_output=True)
            subprocess.run(["git", "config", "user.email", "test@test.com"], cwd=repo_path, capture_output=True)
            subprocess.run(["git", "config", "user.name", "Test User"], cwd=repo_path, capture_output=True)

            msgs = [
                "Fix login bug",
                "Fix authentication error",
                "Add user feature",
                "Add admin panel",
                "Refactor auth module",
            ]
            for i, msg in enumerate(msgs):
                test_file = repo_path / f"file{i}.py"
                test_file.write_text(f"# {msg}")
                subprocess.run(["git", "add", f"file{i}.py"], cwd=repo_path, capture_output=True)
                subprocess.run(["git", "commit", "-m", msg], cwd=repo_path, capture_output=True)

            trends = self.analyzer.get_keyword_trends(repo_path, window_days=7, top_n=10)
            assert isinstance(trends, list)
            for t in trends:
                assert t.keyword
                assert len(t.windows) > 0


class TestAnalyzeCommitMessages:
    """Tests for convenience function."""

    def test_convenience_function(self) -> None:
        import tempfile
        import subprocess

        with tempfile.TemporaryDirectory() as tmpdir:
            repo_path = Path(tmpdir)
            subprocess.run(["git", "init"], cwd=repo_path, capture_output=True)
            subprocess.run(["git", "config", "user.email", "test@test.com"], cwd=repo_path, capture_output=True)
            subprocess.run(["git", "config", "user.name", "Test User"], cwd=repo_path, capture_output=True)

            test_file = repo_path / "test.py"
            test_file.write_text("print('hello')")
            subprocess.run(["git", "add", "test.py"], cwd=repo_path, capture_output=True)
            subprocess.run(["git", "commit", "-m", "Initial commit"], cwd=repo_path, capture_output=True)

            result = analyze_commit_messages(repo_path)
            assert result["summary"]["total_commits"] == 1
            assert len(result["analyses"]) == 1


if __name__ == "__main__":
    pytest.main([__file__, "-v"])