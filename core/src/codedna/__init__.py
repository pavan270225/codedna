"""CodeDNA - Local AI-code attribution with in-source provenance."""

__version__ = "0.1.0"
__all__ = [
    "Attribution",
    "AttributionLabel",
    "ProvenanceRegion",
    "ProvenanceHeader",
    "Classifier",
    "ClassifierConfig",
    "EditEvent",
    "Store",
    "HeaderWriter",
    "HeaderParser",
    "round_trip_test",
    "IPCServer",
    "LLMClassifier",
    "LLMClassifierConfig",
    "create_llm_classifier",
    "GitAnalytics",
    "GitCommit",
    "GitRepoStats",
    "CommitFrequency",
    "AuthorActivity",
    "CodeChangeStats",
    "fetch_git_history_cli",
    "get_repo_stats_cli",
    "AnomalyDetector",
    "AnomalyConfig",
    "AnomalyResult",
    "CommitPattern",
    "TimeWindowAnomaly",
    # NLP models
    "SentimentScore",
    "CommitMessageAnalysis",
    "TopicModel",
    "TopicDrift",
    "KeywordTrend",
    "NLPAnalyzer",
    "NLPAnalyzerConfig",
    "analyze_commit_messages",
    # Productivity models
    "ProductivityMetrics",
    "WorkRhythm",
    "BurnoutRisk",
    "ActiveDay",
    "TimeOfDayDistribution",
    "ProductivityAnalyzer",
    "ProductivityConfig",
    # AI Code Classifier models
    "CodeBERTConfig",
    "CodeBERTClassifier",
    "TrainingSample",
    "ClassificationResult",
    "ModelMetrics",
    "AICodeClassifier",
    "create_ai_classifier",
    # Dashboard models
    "DashboardConfig",
    "APIResponse",
    "WebSocketMessage",
    "TimeSeriesData",
    "HeatmapData",
    "DashboardBackend",
    "start_dashboard_server",
    "stop_dashboard_server",
    "get_dashboard_status",
    # GitHub Integration models
    "GitHubAuth",
    "GitHubAuthType",
    "GitHubRateLimit",
    "GitHubRepo",
    "GitHubCommit",
    "GitHubPR",
    "GitHubIssue",
    "GitHubReview",
    "CollectionJob",
    "CollectionStatus",
    "GitHubClient",
    "GitHubClientSync",
]

from .models import (
    Attribution,
    AttributionLabel,
    ProvenanceRegion,
    ProvenanceHeader,
    SentimentScore,
    CommitMessageAnalysis,
    TopicModel,
    TopicDrift,
    KeywordTrend,
    ProductivityMetrics,
    WorkRhythm,
    BurnoutRisk,
    ActiveDay,
    TimeOfDayDistribution,
    DashboardConfig,
    APIResponse,
    WebSocketMessage,
    TimeSeriesData,
    HeatmapData,
)
from .classifier import Classifier, ClassifierConfig, EditEvent
from .store import Store
from .header import HeaderWriter, HeaderParser, round_trip_test
from .ipc import IPCServer
from .llm_classifier import LLMClassifier, LLMClassifierConfig, create_llm_classifier
from .git_analytics import (
    GitAnalytics,
    GitCommit,
    GitRepoStats,
    CommitFrequency,
    AuthorActivity,
    CodeChangeStats,
    fetch_git_history_cli,
    get_repo_stats_cli,
)
from .anomaly_detector import (
    AnomalyDetector,
    AnomalyConfig,
    AnomalyResult,
    CommitPattern,
    TimeWindowAnomaly,
)
from .nlp_analyzer import (
    NLPAnalyzer,
    NLPAnalyzerConfig,
    analyze_commit_messages,
)
from .productivity_analyzer import (
    ProductivityAnalyzer,
    ProductivityConfig,
)
from .ai_code_classifier import (
    CodeBERTConfig,
    CodeBERTClassifier,
    TrainingSample,
    ClassificationResult,
    ModelMetrics,
    AICodeClassifier,
    create_ai_classifier,
)
from .dashboard_backend import (
    DashboardBackend,
    start_dashboard_server,
    stop_dashboard_server,
    get_dashboard_status,
)
from .github_integration import (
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
    GitHubClient,
    GitHubClientSync,
)
