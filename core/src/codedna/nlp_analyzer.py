"""NLP analysis of commit messages: sentiment, topics, keywords, drift."""

from __future__ import annotations

from dataclasses import dataclass, field, asdict
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any
import json
import math
import warnings
from collections import Counter

import numpy as np

# Optional dependencies - handle gracefully
try:
    from vaderSentiment.vaderSentiment import SentimentIntensityAnalyzer
    VADER_AVAILABLE = True
except ImportError:
    VADER_AVAILABLE = False
    SentimentIntensityAnalyzer = None  # type: ignore

try:
    from bertopic import BERTopic
    from sentence_transformers import SentenceTransformer
    BERTOPIC_AVAILABLE = True
except ImportError:
    BERTOPIC_AVAILABLE = False
    BERTopic = None  # type: ignore
    SentenceTransformer = None  # type: ignore

try:
    from sklearn.feature_extraction.text import CountVectorizer
    from sklearn.decomposition import LatentDirichletAllocation
    SKLEARN_AVAILABLE = True
except ImportError:
    SKLEARN_AVAILABLE = False
    CountVectorizer = None  # type: ignore
    LatentDirichletAllocation = None  # type: ignore

from .models import Attribution, AttributionLabel
from .git_analytics import GitCommit
from .store import Store


@dataclass(slots=True)
class SentimentScore:
    """VADER sentiment scores for a commit message."""

    compound: float  # -1 (negative) to 1 (positive)
    positive: float
    neutral: float
    negative: float

    def to_dict(self) -> dict[str, float]:
        return {
            "compound": self.compound,
            "positive": self.positive,
            "neutral": self.neutral,
            "negative": self.negative,
        }

    @classmethod
    def from_dict(cls, data: dict[str, float]) -> SentimentScore:
        return cls(
            compound=data["compound"],
            positive=data["positive"],
            neutral=data["neutral"],
            negative=data["negative"],
        )

    @property
    def label(self) -> str:
        """Human-readable sentiment label."""
        if self.compound >= 0.05:
            return "positive"
        elif self.compound <= -0.05:
            return "negative"
        return "neutral"


@dataclass(slots=True)
class CommitMessageAnalysis:
    """Complete NLP analysis for a single commit message."""

    commit_sha: str
    author_email: str
    author_name: str
    timestamp: datetime
    message: str
    sentiment: SentimentScore
    topics: list[str] = field(default_factory=list)  # Topic labels
    topic_probs: list[float] = field(default_factory=list)  # Probabilities
    keywords: list[str] = field(default_factory=list)
    message_length: int = 0
    word_count: int = 0

    def to_dict(self) -> dict[str, Any]:
        return {
            "commit_sha": self.commit_sha,
            "author_email": self.author_email,
            "author_name": self.author_name,
            "timestamp": self.timestamp.isoformat(),
            "message": self.message,
            "sentiment": self.sentiment.to_dict(),
            "topics": self.topics,
            "topic_probs": self.topic_probs,
            "keywords": self.keywords,
            "message_length": self.message_length,
            "word_count": self.word_count,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> CommitMessageAnalysis:
        return cls(
            commit_sha=data["commit_sha"],
            author_email=data["author_email"],
            author_name=data["author_name"],
            timestamp=datetime.fromisoformat(data["timestamp"]),
            message=data["message"],
            sentiment=SentimentScore.from_dict(data["sentiment"]),
            topics=data.get("topics", []),
            topic_probs=data.get("topic_probs", []),
            keywords=data.get("keywords", []),
            message_length=data.get("message_length", 0),
            word_count=data.get("word_count", 0),
        )


@dataclass(slots=True)
class TopicModel:
    """A discovered topic from commit messages."""

    topic_id: int
    label: str
    keywords: list[str]
    commit_count: int
    avg_sentiment: float
    representative_messages: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "topic_id": self.topic_id,
            "label": self.label,
            "keywords": self.keywords,
            "commit_count": self.commit_count,
            "avg_sentiment": self.avg_sentiment,
            "representative_messages": self.representative_messages,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> TopicModel:
        return cls(
            topic_id=data["topic_id"],
            label=data["label"],
            keywords=data["keywords"],
            commit_count=data["commit_count"],
            avg_sentiment=data["avg_sentiment"],
            representative_messages=data.get("representative_messages", []),
        )


@dataclass(slots=True)
class TopicDrift:
    """Topic drift over time windows."""

    topic_id: int
    topic_label: str
    windows: list[dict[str, Any]]  # {start, end, commit_count, avg_sentiment, keywords}

    def to_dict(self) -> dict[str, Any]:
        return {
            "topic_id": self.topic_id,
            "topic_label": self.topic_label,
            "windows": self.windows,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> TopicDrift:
        return cls(
            topic_id=data["topic_id"],
            topic_label=data["topic_label"],
            windows=data["windows"],
        )


@dataclass(slots=True)
class KeywordTrend:
    """Trending keywords over time."""

    keyword: str
    windows: list[dict[str, Any]]  # {start, end, count, tf_idf}

    def to_dict(self) -> dict[str, Any]:
        return {
            "keyword": self.keyword,
            "windows": self.windows,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> KeywordTrend:
        return cls(
            keyword=data["keyword"],
            windows=data["windows"],
        )


@dataclass(slots=True)
class NLPAnalyzerConfig:
    """Configuration for NLP analyzer."""

    # Topic modeling
    num_topics: int = 10
    min_topic_size: int = 5
    # BERTopic settings
    bertopic_model: str = "all-MiniLM-L6-v2"  # sentence-transformers model
    # LDA settings (fallback)
    lda_max_iter: int = 20
    lda_learning_method: str = "batch"
    # Sentiment
    vader_enabled: bool = True
    # Keyword extraction
    top_keywords_per_topic: int = 10
    top_keywords_overall: int = 20
    # Temporal analysis
    window_days: int = 30
    min_commits_per_window: int = 3


class NLPAnalyzer:
    """NLP analysis of commit messages."""

    def __init__(self, config: NLPAnalyzerConfig | None = None):
        self.config = config or NLPAnalyzerConfig()
        self._sentiment_analyzer: SentimentIntensityAnalyzer | None = None
        self._topic_model: BERTopic | LatentDirichletAllocation | None = None
        self._embedding_model: SentenceTransformer | None = None
        self._vectorizer: CountVectorizer | None = None
        self._store = Store()

    @property
    def sentiment_analyzer(self) -> SentimentIntensityAnalyzer | None:
        """Lazy-load VADER sentiment analyzer."""
        if not VADER_AVAILABLE:
            return None
        if self._sentiment_analyzer is None:
            self._sentiment_analyzer = SentimentIntensityAnalyzer()
        return self._sentiment_analyzer

    def _get_embedding_model(self) -> SentenceTransformer | None:
        """Lazy-load sentence transformer for BERTopic."""
        if not BERTOPIC_AVAILABLE:
            return None
        if self._embedding_model is None:
            self._embedding_model = SentenceTransformer(self.config.bertopic_model)
        return self._embedding_model

    def _get_bertopic_model(self) -> BERTopic | None:
        """Get or create BERTopic model."""
        if not BERTOPIC_AVAILABLE:
            return None
        if self._topic_model is None:
            embedding_model = self._get_embedding_model()
            self._topic_model = BERTopic(
                embedding_model=embedding_model,
                min_topic_size=self.config.min_topic_size,
                nr_topics=self.config.num_topics,
                verbose=False,
            )
        return self._topic_model

    def _get_lda_model(self) -> tuple[LatentDirichletAllocation, CountVectorizer] | None:
        """Get or create LDA model as fallback."""
        if not SKLEARN_AVAILABLE:
            return None
        if self._topic_model is None or self._vectorizer is None:
            self._vectorizer = CountVectorizer(
                max_df=0.95,
                min_df=2,
                stop_words="english",
                max_features=1000,
            )
            self._topic_model = LatentDirichletAllocation(
                n_components=self.config.num_topics,
                max_iter=self.config.lda_max_iter,
                learning_method=self.config.lda_learning_method,
                random_state=42,
            )
        return self._topic_model, self._vectorizer

    def analyze_sentiment(self, text: str) -> SentimentScore:
        """Analyze sentiment of a commit message using VADER."""
        if not self.sentiment_analyzer:
            # Fallback: simple heuristic
            positive_words = {"fix", "add", "improve", "enhance", "optimize", "refactor", "clean", "update", "new", "feature"}
            negative_words = {"bug", "error", "fail", "crash", "crashes", "crashed", "broken", "wrong", "issue", "problem", "critical", "broken"}
            words = text.lower().split()
            pos = sum(1 for w in words if w in positive_words)
            neg = sum(1 for w in words if w in negative_words)
            total = len(words)
            if total == 0:
                return SentimentScore(0.0, 0.0, 1.0, 0.0)
            compound = (pos - neg) / total
            return SentimentScore(
                compound=max(-1.0, min(1.0, compound)),
                positive=pos / total,
                neutral=1.0 - (pos + neg) / total,
                negative=neg / total,
            )

        scores = self.sentiment_analyzer.polarity_scores(text)
        return SentimentScore(
            compound=scores["compound"],
            positive=scores["pos"],
            neutral=scores["neu"],
            negative=scores["neg"],
        )

    def extract_keywords(self, texts: list[str], top_n: int | None = None) -> list[str]:
        """Extract top keywords using TF-IDF."""
        if not SKLEARN_AVAILABLE or not texts:
            # Fallback: simple word frequency
            words = []
            for t in texts:
                words.extend(t.lower().split())
            freq = Counter(w for w in words if len(w) > 3 and w.isalpha())
            return [w for w, _ in freq.most_common(top_n or self.config.top_keywords_overall)]

        vectorizer = CountVectorizer(
            max_df=0.9,
            min_df=1,
            stop_words="english",
            max_features=top_n or self.config.top_keywords_overall,
        )
        try:
            tfidf_matrix = vectorizer.fit_transform(texts)
            feature_names = vectorizer.get_feature_names_out()
            # Sum TF-IDF scores across documents
            scores = np.asarray(tfidf_matrix.sum(axis=0)).flatten()
            top_indices = scores.argsort()[::-1][:top_n or self.config.top_keywords_overall]
            return [feature_names[i] for i in top_indices]
        except Exception:
            # Fallback on any error
            words = []
            for t in texts:
                words.extend(t.lower().split())
            freq = Counter(w for w in words if len(w) > 3 and w.isalpha())
            return [w for w, _ in freq.most_common(top_n or self.config.top_keywords_overall)]

    def extract_topics_bertopic(
        self,
        commits: list[GitCommit],
    ) -> tuple[list[TopicModel], list[CommitMessageAnalysis]]:
        """Extract topics using BERTopic."""
        if not BERTOPIC_AVAILABLE:
            return self.extract_topics_lda(commits)

        messages = [c.message for c in commits]
        model = self._get_bertopic_model()
        if model is None:
            return self.extract_topics_lda(commits)

        try:
            topics, probs = model.fit_transform(messages)

            # Get topic info
            topic_info = model.get_topic_info()
            topic_models = []

            for _, row in topic_info.iterrows():
                topic_id = row["Topic"]
                if topic_id == -1:  # Skip outlier topic
                    continue
                keywords = [w for w, _ in model.get_topic(topic_id)[:self.config.top_keywords_per_topic]]
                # Find representative messages
                topic_commits = [c for i, c in enumerate(commits) if topics[i] == topic_id]
                rep_messages = [c.message for c in topic_commits[:3]]

                # Calculate average sentiment for this topic
                sentiments = [self.analyze_sentiment(c.message).compound for c in topic_commits]
                avg_sentiment = sum(sentiments) / len(sentiments) if sentiments else 0.0

                topic_models.append(TopicModel(
                    topic_id=int(topic_id),
                    label=f"Topic {topic_id}",
                    keywords=keywords,
                    commit_count=len(topic_commits),
                    avg_sentiment=avg_sentiment,
                    representative_messages=rep_messages,
                ))

            # Assign topics to each commit
            analyses = []
            for i, commit in enumerate(commits):
                sentiment = self.analyze_sentiment(commit.message)
                topic_id = topics[i]
                topic_prob = probs[i] if i < len(probs) else 0.0
                topics_list = [f"Topic {topic_id}"] if topic_id != -1 else []
                probs_list = [float(topic_prob)] if topic_id != -1 else []

                analyses.append(CommitMessageAnalysis(
                    commit_sha=commit.sha,
                    author_email=commit.author_email,
                    author_name=commit.author_name,
                    timestamp=commit.author_date,
                    message=commit.message,
                    sentiment=sentiment,
                    topics=topics_list,
                    topic_probs=probs_list,
                    keywords=self.extract_keywords([commit.message], top_n=5),
                    message_length=len(commit.message),
                    word_count=len(commit.message.split()),
                ))

            return topic_models, analyses

        except Exception as e:
            warnings.warn(f"BERTopic failed: {e}. Falling back to LDA.")
            return self.extract_topics_lda(commits)

    def extract_topics_lda(
        self,
        commits: list[GitCommit],
    ) -> tuple[list[TopicModel], list[CommitMessageAnalysis]]:
        """Extract topics using LDA (fallback)."""
        if not SKLEARN_AVAILABLE:
            # No ML available - return basic analysis
            return self._basic_analysis(commits)

        messages = [c.message for c in commits]
        model_result = self._get_lda_model()
        if model_result is None:
            return self._basic_analysis(commits)

        lda_model, vectorizer = model_result

        try:
            # Vectorize messages
            tf_matrix = vectorizer.fit_transform(messages)
            feature_names = vectorizer.get_feature_names_out()

            # Fit LDA
            lda_model.fit(tf_matrix)

            # Extract topics
            topic_models = []
            for topic_idx, topic in enumerate(lda_model.components_):
                top_words_idx = topic.argsort()[:-self.config.top_keywords_per_topic - 1:-1]
                keywords = [feature_names[i] for i in top_words_idx]

                # Find commits belonging to this topic
                doc_topics = lda_model.transform(tf_matrix)
                topic_commits = [
                    c for i, c in enumerate(commits)
                    if doc_topics[i].argmax() == topic_idx
                ]

                rep_messages = [c.message for c in topic_commits[:3]]
                sentiments = [self.analyze_sentiment(c.message).compound for c in topic_commits]
                avg_sentiment = sum(sentiments) / len(sentiments) if sentiments else 0.0

                topic_models.append(TopicModel(
                    topic_id=topic_idx,
                    label=f"Topic {topic_idx}",
                    keywords=keywords,
                    commit_count=len(topic_commits),
                    avg_sentiment=avg_sentiment,
                    representative_messages=rep_messages,
                ))

            # Assign topics to each commit
            doc_topics = lda_model.transform(tf_matrix)
            analyses = []
            for i, commit in enumerate(commits):
                sentiment = self.analyze_sentiment(commit.message)
                topic_id = int(doc_topics[i].argmax())
                topic_prob = float(doc_topics[i].max())

                analyses.append(CommitMessageAnalysis(
                    commit_sha=commit.sha,
                    author_email=commit.author_email,
                    author_name=commit.author_name,
                    timestamp=commit.author_date,
                    message=commit.message,
                    sentiment=sentiment,
                    topics=[f"Topic {topic_id}"],
                    topic_probs=[topic_prob],
                    keywords=self.extract_keywords([commit.message], top_n=5),
                    message_length=len(commit.message),
                    word_count=len(commit.message.split()),
                ))

            return topic_models, analyses

        except Exception as e:
            warnings.warn(f"LDA failed: {e}. Using basic analysis.")
            return self._basic_analysis(commits)

    def _basic_analysis(
        self,
        commits: list[GitCommit],
    ) -> tuple[list[TopicModel], list[CommitMessageAnalysis]]:
        """Basic analysis without ML models."""
        # Group by common prefixes/keywords in messages
        topic_keywords: dict[str, list[GitCommit]] = {}

        for commit in commits:
            # Simple heuristic: first word as topic hint
            words = commit.message.strip().split()
            if words:
                key = words[0].lower().rstrip(":")
            else:
                key = "other"

            if key not in topic_keywords:
                topic_keywords[key] = []
            topic_keywords[key].append(commit)

        topic_models = []
        for topic_id, (label, topic_commits) in enumerate(topic_keywords.items()):
            if len(topic_commits) < self.config.min_topic_size:
                continue
            keywords = self.extract_keywords([c.message for c in topic_commits], top_n=self.config.top_keywords_per_topic)
            sentiments = [self.analyze_sentiment(c.message).compound for c in topic_commits]
            avg_sentiment = sum(sentiments) / len(sentiments) if sentiments else 0.0

            topic_models.append(TopicModel(
                topic_id=topic_id,
                label=label.capitalize(),
                keywords=keywords,
                commit_count=len(topic_commits),
                avg_sentiment=avg_sentiment,
                representative_messages=[c.message for c in topic_commits[:3]],
            ))

        analyses = []
        for commit in commits:
            sentiment = self.analyze_sentiment(commit.message)
            words = commit.message.strip().split()
            topic_label = words[0].lower().rstrip(":") if words else "other"

            analyses.append(CommitMessageAnalysis(
                commit_sha=commit.sha,
                author_email=commit.author_email,
                author_name=commit.author_name,
                timestamp=commit.author_date,
                message=commit.message,
                sentiment=sentiment,
                topics=[topic_label],
                topic_probs=[1.0],
                keywords=self.extract_keywords([commit.message], top_n=5),
                message_length=len(commit.message),
                word_count=len(commit.message.split()),
            ))

        return topic_models, analyses

    def analyze_commit_messages(
        self,
        repo_path: Path | str,
        since: datetime | None = None,
        until: datetime | None = None,
        author_email: str | None = None,
        method: str = "auto",  # "vader", "bertopic", "lda", "auto"
    ) -> dict[str, Any]:
        """Analyze commit messages: sentiment, topics, keywords."""
        from .git_analytics import GitAnalytics

        analytics = GitAnalytics(repo_path)
        commits = analytics.fetch_git_history(since=since, until=until, author=author_email)

        if not commits:
            return {
                "analyses": [],
                "topics": [],
                "summary": {
                    "total_commits": 0,
                    "avg_sentiment": 0.0,
                    "sentiment_distribution": {"positive": 0, "neutral": 0, "negative": 0},
                },
            }

        # Sentiment analysis for all commits
        analyses = []
        for commit in commits:
            sentiment = self.analyze_sentiment(commit.message)
            analyses.append(CommitMessageAnalysis(
                commit_sha=commit.sha,
                author_email=commit.author_email,
                author_name=commit.author_name,
                timestamp=commit.author_date,
                message=commit.message,
                sentiment=sentiment,
                keywords=self.extract_keywords([commit.message], top_n=5),
                message_length=len(commit.message),
                word_count=len(commit.message.split()),
            ))

        # Topic modeling based on method
        if method == "bertopic" and BERTOPIC_AVAILABLE:
            topics, analyses = self.extract_topics_bertopic(commits)
        elif method == "lda" and SKLEARN_AVAILABLE:
            topics, analyses = self.extract_topics_lda(commits)
        else:
            # Auto: prefer BERTopic, then LDA, then basic
            if BERTOPIC_AVAILABLE:
                topics, analyses = self.extract_topics_bertopic(commits)
            elif SKLEARN_AVAILABLE:
                topics, analyses = self.extract_topics_lda(commits)
            else:
                topics, analyses = self._basic_analysis(commits)

        # Summary statistics
        sentiment_dist = {"positive": 0, "neutral": 0, "negative": 0}
        total_compound = 0.0
        for a in analyses:
            sentiment_dist[a.sentiment.label] += 1
            total_compound += a.sentiment.compound

        return {
            "analyses": [a.to_dict() for a in analyses],
            "topics": [t.to_dict() for t in topics],
            "summary": {
                "total_commits": len(commits),
                "avg_sentiment": total_compound / len(analyses) if analyses else 0.0,
                "sentiment_distribution": sentiment_dist,
            },
        }

    def get_topics(
        self,
        repo_path: Path | str,
        num_topics: int | None = None,
        since: datetime | None = None,
        until: datetime | None = None,
        author_email: str | None = None,
    ) -> list[TopicModel]:
        """Get topic models for a repository."""
        config = self.config
        if num_topics:
            config = NLPAnalyzerConfig(**{**asdict(config), "num_topics": num_topics})

        analyzer = NLPAnalyzer(config)
        result = analyzer.analyze_commit_messages(repo_path, since, until, author_email)
        return [TopicModel.from_dict(t) for t in result["topics"]]

    def get_sentiment_timeline(
        self,
        repo_path: Path | str,
        since: datetime | None = None,
        until: datetime | None = None,
        author_email: str | None = None,
        window_days: int | None = None,
    ) -> list[dict[str, Any]]:
        """Get sentiment timeline over time windows."""
        from .git_analytics import GitAnalytics

        analytics = GitAnalytics(repo_path)
        commits = analytics.fetch_git_history(since=since, until=until, author=author_email)

        if not commits:
            return []

        window_size = timedelta(days=window_days or self.config.window_days)
        sorted_commits = sorted(commits, key=lambda c: c.author_date)

        start = sorted_commits[0].author_date
        end = sorted_commits[-1].author_date
        current_start = start

        timeline = []
        while current_start <= end:
            current_end = current_start + window_size
            window_commits = [c for c in sorted_commits if current_start <= c.author_date < current_end]

            if window_commits:
                sentiments = [self.analyze_sentiment(c.message).compound for c in window_commits]
                avg_sentiment = sum(sentiments) / len(sentiments)
                dist = {"positive": 0, "neutral": 0, "negative": 0}
                for s in sentiments:
                    if s >= 0.05:
                        dist["positive"] += 1
                    elif s <= -0.05:
                        dist["negative"] += 1
                    else:
                        dist["neutral"] += 1

                timeline.append({
                    "window_start": current_start.isoformat(),
                    "window_end": current_end.isoformat(),
                    "commit_count": len(window_commits),
                    "avg_sentiment": avg_sentiment,
                    "sentiment_distribution": dist,
                })

            current_start += window_size

        return timeline

    def get_topic_drift(
        self,
        repo_path: Path | str,
        since: datetime | None = None,
        until: datetime | None = None,
        author_email: str | None = None,
        window_days: int | None = None,
        num_topics: int | None = None,
    ) -> list[TopicDrift]:
        """Analyze topic drift over time windows."""
        from .git_analytics import GitAnalytics

        analytics = GitAnalytics(repo_path)
        commits = analytics.fetch_git_history(since=since, until=until, author=author_email)

        if not commits:
            return []

        # First, get overall topics
        config = self.config
        if num_topics:
            config = NLPAnalyzerConfig(**{**asdict(config), "num_topics": num_topics})
        analyzer = NLPAnalyzer(config)
        topics, _ = analyzer.extract_topics_bertopic(commits) if BERTOPIC_AVAILABLE else analyzer.extract_topics_lda(commits)

        if not topics:
            return []

        window_size = timedelta(days=window_days or self.config.window_days)
        sorted_commits = sorted(commits, key=lambda c: c.author_date)
        start = sorted_commits[0].author_date
        end = sorted_commits[-1].author_date

        drifts = []
        for topic in topics:
            windows = []
            current_start = start

            while current_start <= end:
                current_end = current_start + window_size
                window_commits = [c for c in sorted_commits if current_start <= c.author_date < current_end]

                if len(window_commits) >= self.config.min_commits_per_window:
                    # Get keywords for this window
                    keywords = self.extract_keywords(
                        [c.message for c in window_commits],
                        top_n=self.config.top_keywords_per_topic,
                    )
                    sentiments = [self.analyze_sentiment(c.message).compound for c in window_commits]
                    avg_sentiment = sum(sentiments) / len(sentiments)

                    windows.append({
                        "window_start": current_start.isoformat(),
                        "window_end": current_end.isoformat(),
                        "commit_count": len(window_commits),
                        "avg_sentiment": avg_sentiment,
                        "keywords": keywords,
                    })

                current_start += window_size

            if windows:
                drifts.append(TopicDrift(
                    topic_id=topic.topic_id,
                    topic_label=topic.label,
                    windows=windows,
                ))

        return drifts

    def get_keyword_trends(
        self,
        repo_path: Path | str,
        since: datetime | None = None,
        until: datetime | None = None,
        author_email: str | None = None,
        window_days: int | None = None,
        top_n: int | None = None,
    ) -> list[KeywordTrend]:
        """Get trending keywords over time."""
        from .git_analytics import GitAnalytics

        analytics = GitAnalytics(repo_path)
        commits = analytics.fetch_git_history(since=since, until=until, author=author_email)

        if not commits:
            return []

        window_size = timedelta(days=window_days or self.config.window_days)
        sorted_commits = sorted(commits, key=lambda c: c.author_date)
        start = sorted_commits[0].author_date
        end = sorted_commits[-1].author_date

        # Get overall top keywords
        all_messages = [c.message for c in sorted_commits]
        top_keywords = self.extract_keywords(all_messages, top_n=top_n or self.config.top_keywords_overall)

        trends = []
        for keyword in top_keywords:
            windows = []
            current_start = start

            while current_start <= end:
                current_end = current_start + window_size
                window_commits = [c for c in sorted_commits if current_start <= c.author_date < current_end]

                if window_commits:
                    count = sum(1 for c in window_commits if keyword.lower() in c.message.lower())
                    if count > 0:
                        # Simple TF-IDF approximation
                        tf = count / len(window_commits)
                        idf = math.log(len(sorted_commits) / max(1, sum(1 for c in sorted_commits if keyword.lower() in c.message.lower())))
                        tf_idf = tf * idf

                        windows.append({
                            "window_start": current_start.isoformat(),
                            "window_end": current_end.isoformat(),
                            "count": count,
                            "tf_idf": tf_idf,
                        })

                current_start += window_size

            if windows:
                trends.append(KeywordTrend(keyword=keyword, windows=windows))

        return trends


def analyze_commit_messages(
    repo: Path | str,
    since: datetime | None = None,
    until: datetime | None = None,
    author: str | None = None,
    method: str = "auto",
) -> dict[str, Any]:
    """Convenience function for CLI/integration."""
    analyzer = NLPAnalyzer()
    return analyzer.analyze_commit_messages(repo, since, until, author, method)