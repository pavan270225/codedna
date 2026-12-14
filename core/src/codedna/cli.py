"""CLI entry point for CodeDNA."""

from __future__ import annotations

import json
import sys
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

import click
from rich.console import Console
from rich.table import Table
from rich.panel import Panel
from rich.progress import Progress, SpinnerColumn, TextColumn

from .models import (
    AttributionLabel,
    ProvenanceHeader,
    ProvenanceRegion,
    ProductivityMetrics,
    WorkRhythm,
    BurnoutRisk,
    ActiveDay,
)
from .store import Store
from .classifier import Classifier, ClassifierConfig, EditEvent
from .header import HeaderWriter, HeaderParser, round_trip_test
from .llm_classifier import LLMClassifier, LLMClassifierConfig
from .ai_code_classifier import AICodeClassifier, CodeBERTConfig, TrainingSample, ClassificationResult, ModelMetrics
from .git_analytics import GitAnalytics, GitRepoStats, CommitFrequency, AuthorActivity, CodeChangeStats
from .anomaly_detector import AnomalyDetector, AnomalyConfig
from .nlp_analyzer import NLPAnalyzer, NLPAnalyzerConfig
from .productivity_analyzer import ProductivityAnalyzer, ProductivityConfig
from .dashboard_backend import start_dashboard_server, stop_dashboard_server, get_dashboard_status
from .github_integration import (
    GitHubAuth,
    GitHubAuthType,
    GitHubClientSync,
    CollectionJob,
    CollectionStatus,
)


console = Console()


@click.group()
@click.version_option(version="0.1.0")
def main() -> None:
    """CodeDNA - Local AI-code attribution with in-source provenance."""
    pass


@main.command()
@click.argument("path", type=click.Path(exists=True, path_type=Path), default=".")
@click.option("--format", "fmt", type=click.Choice(["table", "json", "summary"]), default="table")
def scan(path: Path, fmt: str) -> None:
    """Scan a file or directory and show attribution report."""
    store = Store()

    if path.is_file():
        files = [path]
    else:
        files = list(path.rglob("*.py")) + list(path.rglob("*.ts")) + list(path.rglob("*.js"))

    all_attrs = []
    for f in files:
        attrs = store.get_for_file(f)
        all_attrs.extend(attrs)

    if fmt == "json":
        console.print(json.dumps([a.to_dict() for a in all_attrs], indent=2))
        return

    if fmt == "summary":
        human, ai = store.get_ratio()
        total = human + ai
        pct = (human / total * 100) if total > 0 else 0
        console.print(f"[green]Human:[/green] {human} lines  [blue]AI:[/blue] {ai} lines  [bold]{pct:.1f}% human[/bold]")
        return

    # Table format
    table = Table(title="CodeDNA Attribution Report")
    table.add_column("File", style="cyan")
    table.add_column("Lines", justify="right")
    table.add_column("Label", justify="center")
    table.add_column("Confidence", justify="right")

    for attr in all_attrs:
        color = attr.label.color
        table.add_row(
            str(attr.file),
            str(len(attr)),
            f"[{color}]{attr.label.value}[/{color}]",
            f"{attr.confidence:.0%}",
        )

    console.print(table)

    human, ai = store.get_ratio()
    total = human + ai
    pct = (human / total * 100) if total > 0 else 0
    console.print(f"\n[bold]Total:[/bold] Human={human}, AI={ai} ({pct:.1f}% human)")


@main.command()
@click.argument("file", type=click.Path(exists=True, path_type=Path))
def ratio(file: Path) -> None:
    """Show H/AI ratio for a single file."""
    store = Store()
    human, ai = store.get_ratio(file)
    total = human + ai
    pct = (human / total * 100) if total > 0 else 0

    console.print(Panel.fit(
        f"[green]Human:[/green] {human} lines\n[blue]AI:[/blue] {ai} lines\n[bold]{pct:.1f}% human[/bold]",
        title=f"Ratio for {file}",
        border_style="cyan",
    ))


@main.command()
@click.argument("file", type=click.Path(exists=True, path_type=Path))
@click.option("--on/--off", default=True, help="Enable or disable headers")
def headers(file: Path, on: bool) -> None:
    """Toggle in-source provenance headers for a file."""
    writer = HeaderWriter(enabled=on)

    if on:
        # Generate a sample header from store
        store = Store()
        attrs = store.get_for_file(file)
        if not attrs:
            console.print("[yellow]No attribution data found. Run classification first.[/yellow]")
            return

        classifier = Classifier()
        regions = classifier.to_provenance_regions(attrs)
        header = ProvenanceHeader(regions=regions)

        if writer.write_header(file, header):
            console.print(f"[green]✓[/green] Provenance header written to {file}")
        else:
            console.print("[yellow]Header already up to date[/yellow]")
    else:
        if writer.remove_header(file):
            console.print(f"[green]✓[/green] Provenance header removed from {file}")
        else:
            console.print("[yellow]No header found[/yellow]")


@main.command()
@click.argument("file", type=click.Path(exists=True, path_type=Path))
def verify(file: Path) -> None:
    """Verify round-trip integrity of provenance header."""
    # Create a test header
    header = ProvenanceHeader(
        regions=[
            ProvenanceRegion(1, 10, AttributionLabel.HUMAN, 0.9, "human", ["type-hints"]),
            ProvenanceRegion(11, 20, AttributionLabel.AI_GENERATED, 0.85, "copilot", []),
        ],
        used_by=["codedna-cli"],
        rules=["no-secrets", "type-hints"],
    )

    if round_trip_test(file, header):
        console.print(f"[green]✓[/green] Round-trip test passed for {file}")
    else:
        console.print(f"[red]✗[/red] Round-trip test failed for {file}")


@main.command()
@click.option("--llm", is_flag=True, help="Enable LLM-assisted classification (requires API key)")
@click.option("--llm-provider", type=click.Choice(["openai", "anthropic"]), default="anthropic", help="LLM provider")
@click.option("--llm-model", default="claude-3-5-sonnet-20241022", help="LLM model name")
@click.option("--llm-api-key-env", default="CODEDNA_API_KEY", help="Environment variable for API key")
def server(llm: bool, llm_provider: str, llm_model: str, llm_api_key_env: str) -> None:
    """Run stdio IPC server for VS Code extension."""
    import asyncio
    from .ipc import IPCServer
    from .llm_classifier import LLMClassifier, LLMClassifierConfig

    if llm:
        llm_config = LLMClassifierConfig(
            provider=llm_provider,
            model=llm_model,
            api_key_env=llm_api_key_env,
        )
        llm_classifier: LLMClassifier | None = LLMClassifier(llm_config)
        if llm_classifier is not None and llm_classifier.enabled:
            console.print(f"[green]LLM classifier enabled:[/green] {llm_provider}/{llm_model}")
        else:
            console.print(f"[yellow]LLM classifier disabled:[/yellow] {llm_api_key_env} not set")
            llm_classifier = None
    else:
        llm_classifier = None

    server = IPCServer(llm_classifier=llm_classifier)
    asyncio.run(server.run())


@main.command()
@click.argument("repo", type=click.Path(exists=True, path_type=Path), default=".")
@click.option("--since", type=int, default=30, help="Days back to fetch history")
@click.option("--until", type=int, default=0, help="Days back to stop (0 = now)")
@click.option("--author", type=str, default=None, help="Filter by author name/email")
@click.option("--max-count", type=int, default=None, help="Maximum commits to fetch")
@click.option("--format", "fmt", type=click.Choice(["table", "json"]), default="table")
def git_history(repo: Path, since: int, until: int, author: str | None, max_count: int | None, fmt: str) -> None:
    """Fetch and display git commit history."""
    analytics = GitAnalytics(repo)
    since_dt = datetime.now() - timedelta(days=since)
    until_dt = datetime.now() - timedelta(days=until) if until > 0 else None

    commits = analytics.fetch_git_history(since=since_dt, until=until_dt, author=author, max_count=max_count)

    if fmt == "json":
        console.print(json.dumps([c.to_dict() for c in commits], indent=2, default=str))
        return

    # Table format
    table = Table(title=f"Git History for {repo}")
    table.add_column("SHA", style="cyan", width=10)
    table.add_column("Date", style="green", width=16)
    table.add_column("Author", style="yellow", width=20)
    table.add_column("Message", style="white", width=50)
    table.add_column("Files", justify="right", width=6)
    table.add_column("+/-", justify="right", width=10)

    for c in commits:
        date_str = c.author_date.strftime("%Y-%m-%d %H:%M")
        msg = c.message[:60] + "..." if len(c.message) > 60 else c.message
        table.add_row(
            c.sha[:8],
            date_str,
            c.author_name[:18],
            msg,
            str(c.files_changed),
            f"+{c.insertions}/-{c.deletions}",
        )

    console.print(table)
    console.print(f"\n[bold]Total:[/bold] {len(commits)} commits")


@main.command()
@click.argument("repo", type=click.Path(exists=True, path_type=Path), default=".")
@click.option("--since", type=int, default=30, help="Days back to analyze")
@click.option("--until", type=int, default=0, help="Days back to stop (0 = now)")
@click.option("--author", type=str, default=None, help="Filter by author name/email")
@click.option("--format", "fmt", type=click.Choice(["table", "json"]), default="table")
def git_stats(repo: Path, since: int, until: int, author: str | None, fmt: str) -> None:
    """Show repository statistics."""
    analytics = GitAnalytics(repo)
    since_dt = datetime.now() - timedelta(days=since)
    until_dt = datetime.now() - timedelta(days=until) if until > 0 else None

    stats = analytics.get_repo_stats(since=since_dt, until=until_dt, author=author)

    if fmt == "json":
        console.print(json.dumps(stats.to_dict(), indent=2, default=str))
        return

    # Overview panel
    console.print(Panel.fit(
        f"[bold]Repository:[/bold] {stats.repo_path}\n"
        f"[bold]Current Branch:[/bold] {stats.current_branch}\n"
        f"[bold]Remote:[/bold] {stats.remote_url or 'N/A'}\n"
        f"[bold]Commits:[/bold] {stats.commit_count}  "
        f"[bold]Authors:[/bold] {stats.author_count}\n"
        f"[bold]Date Range:[/bold] {stats.date_range[0].strftime('%Y-%m-%d')} to {stats.date_range[1].strftime('%Y-%m-%d')}",
        title="Repo Overview",
        border_style="cyan",
    ))

    # Frequency
    freq = stats.frequency
    console.print(Panel.fit(
        f"[bold]Total Commits:[/bold] {freq.total_commits}\n"
        f"[bold]Commits/Day:[/bold] {freq.commits_per_day:.2f}\n"
        f"[bold]Commits/Week:[/bold] {freq.commits_per_week:.2f}\n"
        f"[bold]Longest Streak:[/bold] {freq.streak_days} days",
        title="Commit Frequency",
        border_style="green",
    ))

    # Authors table
    if stats.authors:
        table = Table(title="Top Authors")
        table.add_column("Author", style="cyan")
        table.add_column("Commits", justify="right")
        table.add_column("Insertions", justify="right", style="green")
        table.add_column("Deletions", justify="right", style="red")
        table.add_column("Files", justify="right")
        table.add_column("Avg Size", justify="right")

        for a in stats.authors[:10]:
            table.add_row(
                a.author_name[:25],
                str(a.commit_count),
                str(a.total_insertions),
                str(a.total_deletions),
                str(len(a.files_touched)),
                f"{a.avg_commit_size:.1f}",
            )
        console.print(table)

    # Code changes
    cc = stats.code_changes
    console.print(Panel.fit(
        f"[bold]Files Changed:[/bold] {cc.total_files_changed}\n"
        f"[bold]Insertions:[/bold] {cc.total_insertions}  "
        f"[bold]Deletions:[/bold] {cc.total_deletions}\n"
        f"[bold]Net Change:[/bold] {cc.net_change:+d}",
        title="Code Changes",
        border_style="blue",
    ))

    # Top extensions
    if cc.by_extension:
        table = Table(title="Changes by Extension")
        table.add_column("Extension", style="cyan")
        table.add_column("Insertions", justify="right", style="green")
        table.add_column("Deletions", justify="right", style="red")
        table.add_column("Files", justify="right")

        for ext, data in sorted(cc.by_extension.items(), key=lambda x: x[1]["insertions"] + x[1]["deletions"], reverse=True)[:10]:
            table.add_row(ext, str(data["insertions"]), str(data["deletions"]), str(data["files"]))
        console.print(table)

    # Largest commits
    if cc.largest_commits:
        table = Table(title="Largest Commits")
        table.add_column("SHA", style="cyan", width=10)
        table.add_column("Message", style="white", width=50)
        table.add_column("+/-", justify="right", width=15)

        for c in cc.largest_commits:
            msg = c["message"][:60] + "..." if len(c["message"]) > 60 else c["message"]
            table.add_row(c["sha"], msg, f"+{c['insertions']}/-{c['deletions']}")
        console.print(table)


@main.command()
@click.argument("repo", type=click.Path(exists=True, path_type=Path), default=".")
@click.option("--contamination", type=float, default=0.1, help="Expected fraction of outliers (0-0.5)")
@click.option("--window", "window_days", type=int, default=7, help="Analysis window in days")
@click.option("--since", type=int, default=30, help="Days back to fetch history")
@click.option("--until", type=int, default=0, help="Days back to stop (0 = now)")
@click.option("--author", type=str, default=None, help="Filter by author name/email")
@click.option("--min-commits", type=int, default=10, help="Minimum commits required")
@click.option("--n-estimators", type=int, default=100, help="Number of trees in ensemble")
@click.option("--format", "fmt", type=click.Choice(["table", "json", "summary"]), default="table")
def anomalies(repo: Path, contamination: float, window_days: int, since: int, until: int, author: str | None, min_commits: int, n_estimators: int, fmt: str) -> None:
    """Detect anomalies in commit patterns using Isolation Forest."""
    config = AnomalyConfig(
        contamination=contamination,
        window_days=window_days,
        min_commits=min_commits,
        n_estimators=n_estimators,
    )

    since_dt = datetime.now() - timedelta(days=since)
    until_dt = datetime.now() - timedelta(days=until) if until > 0 else None

    with Progress(SpinnerColumn(), TextColumn("[progress.description]{task.description}"), console=console) as progress:
        task = progress.add_task("Running anomaly detection...", total=None)
        detector = AnomalyDetector(config)
        result = detector.detect_anomalies(repo, since=since_dt, until=until_dt, author_email=author)
        progress.update(task, completed=True)

    # Store result
    store = Store()
    store.add_anomaly_result(result)

    if fmt == "json":
        console.print(json.dumps(result.to_dict(), indent=2, default=str))
        return

    if fmt == "summary":
        summary = detector.get_anomaly_summary(result)
        console.print(Panel.fit(
            f"[bold]Total Commits:[/bold] {summary['total_commits']}\n"
            f"[bold]Total Anomalies:[/bold] {summary['total_anomalies']}\n"
            f"[bold]Anomaly Rate:[/bold] {summary['anomaly_rate_pct']:.2f}%\n"
            f"[bold]Anomalous Windows:[/bold] {summary['anomalous_windows']}\n"
            f"[bold]Window Anomaly Rate:[/bold] {summary['window_anomaly_rate']:.2f}%",
            title=f"Anomaly Summary for {repo}",
            border_style="cyan",
        ))
        return

    # Table format - show commit anomalies
    table = Table(title=f"Commit Anomalies for {repo}")
    table.add_column("SHA", style="cyan", width=10)
    table.add_column("Author", style="yellow", width=20)
    table.add_column("Date", style="green", width=16)
    table.add_column("Score", justify="right", width=8)
    table.add_column("Anomaly", justify="center", width=10)
    table.add_column("Types", style="red", width=25)

    for c in result.commit_anomalies:
        date_str = c["timestamp"][:16].replace("T", " ")
        types = ", ".join(c["anomaly_types"]) if c["anomaly_types"] else "-"
        is_anomaly = "[red]YES[/red]" if c["is_anomaly"] else "[green]NO[/green]"
        table.add_row(
            c["sha"][:8],
            c["author_name"][:18],
            date_str,
            f"{c['anomaly_score']:.3f}",
            is_anomaly,
            types,
        )

    console.print(table)

    # Summary panel
    console.print(Panel.fit(
        f"[bold]Total Commits:[/bold] {result.total_commits_analyzed}\n"
        f"[bold]Total Anomalies:[/bold] {result.total_anomalies}\n"
        f"[bold]Anomaly Rate:[/bold] {result.total_anomalies / max(result.total_commits_analyzed, 1) * 100:.2f}%",
        title="Summary",
        border_style="cyan",
    ))


@main.command()
@click.argument("repo", type=click.Path(exists=True, path_type=Path), default=".")
@click.option("--format", "fmt", type=click.Choice(["table", "json"]), default="table")
def anomaly_report(repo: Path, fmt: str) -> None:
    """Show anomaly detection report for a repository."""
    store = Store()
    result = store.get_latest_anomaly_result(str(repo))

    if not result:
        console.print("[yellow]No anomaly analysis found. Run 'codedna anomalies' first.[/yellow]")
        return

    detector = AnomalyDetector()
    summary = detector.get_anomaly_summary(result)

    if fmt == "json":
        console.print(json.dumps(summary, indent=2, default=str))
        return

    # Summary panel
    console.print(Panel.fit(
        f"[bold]Total Commits:[/bold] {summary['total_commits']}\n"
        f"[bold]Total Anomalies:[/bold] {summary['total_anomalies']}\n"
        f"[bold]Anomaly Rate:[/bold] {summary['anomaly_rate_pct']:.2f}%\n"
        f"[bold]Anomalous Windows:[/bold] {summary['anomalous_windows']}\n"
        f"[bold]Window Anomaly Rate:[/bold] {summary['window_anomaly_rate']:.2f}%\n"
        f"[bold]Analysis Period:[/bold] {summary['analysis_period_days']} days",
        title=f"Anomaly Report for {repo}",
        border_style="cyan",
    ))

    # Top authors table
    if summary["top_anomalous_authors"]:
        table = Table(title="Top Anomalous Authors")
        table.add_column("Author", style="cyan")
        table.add_column("Anomalies", justify="right", style="red")
        for a in summary["top_anomalous_authors"]:
            table.add_row(a["author"], str(a["count"]))
        console.print(table)

    # Anomaly types
    if summary["anomaly_types"]:
        table = Table(title="Anomaly Types")
        table.add_column("Type", style="cyan")
        table.add_column("Count", justify="right", style="red")
        for t, count in sorted(summary["anomaly_types"].items(), key=lambda x: x[1], reverse=True):
            table.add_row(t, str(count))
        console.print(table)

    # Window anomalies
    anomalous_windows = [w for w in result.window_anomalies if w.is_anomaly]
    if anomalous_windows:
        table = Table(title="Anomalous Time Windows")
        table.add_column("Window", style="cyan", width=25)
        table.add_column("Author", style="yellow", width=20)
        table.add_column("Score", justify="right", width=8)
        table.add_column("Commits", justify="right", width=8)
        table.add_column("Flagged", justify="right", width=8)

        for w in anomalous_windows[:20]:
            win_str = f"{w.window_start.strftime('%Y-%m-%d')} to {w.window_end.strftime('%Y-%m-%d')}"
            table.add_row(
                win_str,
                w.author_name[:18],
                f"{w.anomaly_score:.3f}",
                str(w.commit_count),
                str(len(w.flagged_commits)),
            )
        console.print(table)


# NLP Commands

@main.group()
def nlp() -> None:
    """NLP analysis of commit messages."""
    pass


@nlp.command("analyze")
@click.argument("repo", type=click.Path(exists=True, path_type=Path), default=".")
@click.option("--since", type=int, default=30, help="Days back to fetch history")
@click.option("--until", type=int, default=0, help="Days back to stop (0 = now)")
@click.option("--author", type=str, default=None, help="Filter by author name/email")
@click.option("--method", type=click.Choice(["auto", "vader", "bertopic", "lda"]), default="auto", help="Topic modeling method")
@click.option("--format", "fmt", type=click.Choice(["table", "json", "summary"]), default="table")
def nlp_analyze(repo: Path, since: int, until: int, author: str | None, method: str, fmt: str) -> None:
    """Analyze commit messages: sentiment, topics, keywords."""
    since_dt = datetime.now() - timedelta(days=since)
    until_dt = datetime.now() - timedelta(days=until) if until > 0 else None

    analyzer = NLPAnalyzer()
    with Progress(SpinnerColumn(), TextColumn("[progress.description]{task.description}"), console=console) as progress:
        task = progress.add_task("Analyzing commit messages...", total=None)
        result = analyzer.analyze_commit_messages(repo, since=since_dt, until=until_dt, author_email=author, method=method)
        progress.update(task, completed=True)

    if fmt == "json":
        console.print(json.dumps(result, indent=2, default=str))
        return

    summary = result["summary"]
    console.print(Panel.fit(
        f"[bold]Total Commits:[/bold] {summary['total_commits']}\n"
        f"[bold]Avg Sentiment:[/bold] {summary['avg_sentiment']:.3f}\n"
        f"[bold]Positive:[/bold] {summary['sentiment_distribution']['positive']}  "
        f"[bold]Neutral:[/bold] {summary['sentiment_distribution']['neutral']}  "
        f"[bold]Negative:[/bold] {summary['sentiment_distribution']['negative']}\n"
        f"[bold]Topics Found:[/bold] {len(result['topics'])}",
        title=f"NLP Analysis for {repo}",
        border_style="cyan",
    ))

    if fmt == "summary":
        return

    # Topics table
    if result["topics"]:
        table = Table(title="Discovered Topics")
        table.add_column("Topic ID", justify="right", style="cyan")
        table.add_column("Label", style="white")
        table.add_column("Commits", justify="right", style="green")
        table.add_column("Avg Sentiment", justify="right", style="yellow")
        table.add_column("Keywords", style="blue", width=50)

        for t in result["topics"]:
            keywords = ", ".join(t["keywords"][:5])
            table.add_row(
                str(t["topic_id"]),
                t["label"],
                str(t["commit_count"]),
                f"{t['avg_sentiment']:.3f}",
                keywords,
            )
        console.print(table)

    # Sentiment timeline (last 5 windows)
    # Not shown in table format for brevity


@nlp.command("topics")
@click.argument("repo", type=click.Path(exists=True, path_type=Path), default=".")
@click.option("--since", type=int, default=30, help="Days back to fetch history")
@click.option("--until", type=int, default=0, help="Days back to stop (0 = now)")
@click.option("--author", type=str, default=None, help="Filter by author name/email")
@click.option("--topics", "num_topics", type=int, default=10, help="Number of topics to extract")
@click.option("--format", "fmt", type=click.Choice(["table", "json"]), default="table")
def nlp_topics(repo: Path, since: int, until: int, author: str | None, num_topics: int, fmt: str) -> None:
    """Get topic models for a repository."""
    since_dt = datetime.now() - timedelta(days=since)
    until_dt = datetime.now() - timedelta(days=until) if until > 0 else None

    config = NLPAnalyzerConfig(num_topics=num_topics)
    analyzer = NLPAnalyzer(config)
    topics = analyzer.get_topics(repo, since=since_dt, until=until_dt, author_email=author)

    if fmt == "json":
        console.print(json.dumps([t.to_dict() for t in topics], indent=2, default=str))
        return

    if not topics:
        console.print("[yellow]No topics found.[/yellow]")
        return

    table = Table(title=f"Topics for {repo} (n={num_topics})")
    table.add_column("Topic ID", justify="right", style="cyan")
    table.add_column("Label", style="white")
    table.add_column("Commits", justify="right", style="green")
    table.add_column("Avg Sentiment", justify="right", style="yellow")
    table.add_column("Keywords", style="blue", width=60)
    table.add_column("Representative Messages", style="dim", width=40)

    for t in topics:
        keywords = ", ".join(t.keywords[:8])
        rep = " | ".join(m[:30] for m in t.representative_messages[:2])
        table.add_row(
            str(t.topic_id),
            t.label,
            str(t.commit_count),
            f"{t.avg_sentiment:.3f}",
            keywords,
            rep,
        )
    console.print(table)


@nlp.command("sentiment")
@click.argument("repo", type=click.Path(exists=True, path_type=Path), default=".")
@click.option("--since", type=int, default=30, help="Days back to fetch history")
@click.option("--until", type=int, default=0, help="Days back to stop (0 = now)")
@click.option("--author", type=str, default=None, help="Filter by author name/email")
@click.option("--window", "window_days", type=int, default=30, help="Time window in days")
@click.option("--format", "fmt", type=click.Choice(["table", "json"]), default="table")
def nlp_sentiment(repo: Path, since: int, until: int, author: str | None, window_days: int, fmt: str) -> None:
    """Get sentiment timeline over time windows."""
    since_dt = datetime.now() - timedelta(days=since)
    until_dt = datetime.now() - timedelta(days=until) if until > 0 else None

    analyzer = NLPAnalyzer()
    timeline = analyzer.get_sentiment_timeline(repo, since=since_dt, until=until_dt, author_email=author, window_days=window_days)

    if fmt == "json":
        console.print(json.dumps(timeline, indent=2, default=str))
        return

    if not timeline:
        console.print("[yellow]No sentiment data found.[/yellow]")
        return

    table = Table(title=f"Sentiment Timeline for {repo} (window={window_days}d)")
    table.add_column("Window", style="cyan", width=25)
    table.add_column("Commits", justify="right", style="green")
    table.add_column("Avg Sentiment", justify="right", style="yellow")
    table.add_column("Positive", justify="right", style="green")
    table.add_column("Neutral", justify="right")
    table.add_column("Negative", justify="right", style="red")

    for w in timeline:
        start = w["window_start"][:10]
        end = w["window_end"][:10]
        dist = w["sentiment_distribution"]
        table.add_row(
            f"{start} to {end}",
            str(w["commit_count"]),
            f"{w['avg_sentiment']:.3f}",
            str(dist["positive"]),
            str(dist["neutral"]),
            str(dist["negative"]),
        )
    console.print(table)


@nlp.command("drift")
@click.argument("repo", type=click.Path(exists=True, path_type=Path), default=".")
@click.option("--since", type=int, default=60, help="Days back to fetch history")
@click.option("--until", type=int, default=0, help="Days back to stop (0 = now)")
@click.option("--author", type=str, default=None, help="Filter by author name/email")
@click.option("--window", "window_days", type=int, default=30, help="Time window in days")
@click.option("--topics", "num_topics", type=int, default=10, help="Number of topics to track")
@click.option("--format", "fmt", type=click.Choice(["table", "json"]), default="table")
def nlp_drift(repo: Path, since: int, until: int, author: str | None, window_days: int, num_topics: int, fmt: str) -> None:
    """Analyze topic drift over time windows."""
    since_dt = datetime.now() - timedelta(days=since)
    until_dt = datetime.now() - timedelta(days=until) if until > 0 else None

    config = NLPAnalyzerConfig(num_topics=num_topics)
    analyzer = NLPAnalyzer(config)
    drifts = analyzer.get_topic_drift(repo, since=since_dt, until=until_dt, author_email=author, window_days=window_days, num_topics=num_topics)

    if fmt == "json":
        console.print(json.dumps([d.to_dict() for d in drifts], indent=2, default=str))
        return

    if not drifts:
        console.print("[yellow]No topic drift data found.[/yellow]")
        return

    for drift in drifts:
        table = Table(title=f"Topic Drift: {drift.topic_label} (ID: {drift.topic_id})")
        table.add_column("Window", style="cyan", width=25)
        table.add_column("Commits", justify="right", style="green")
        table.add_column("Avg Sentiment", justify="right", style="yellow")
        table.add_column("Keywords", style="blue", width=60)

        for w in drift.windows:
            start = w["window_start"][:10]
            end = w["window_end"][:10]
            keywords = ", ".join(w["keywords"][:8])
            table.add_row(
                f"{start} to {end}",
                str(w["commit_count"]),
                f"{w['avg_sentiment']:.3f}",
                keywords,
            )
        console.print(table)


@nlp.command("keywords")
@click.argument("repo", type=click.Path(exists=True, path_type=Path), default=".")
@click.option("--since", type=int, default=60, help="Days back to fetch history")
@click.option("--until", type=int, default=0, help="Days back to stop (0 = now)")
@click.option("--author", type=str, default=None, help="Filter by author name/email")
@click.option("--window", "window_days", type=int, default=30, help="Time window in days")
@click.option("--top", "top_n", type=int, default=20, help="Number of top keywords to track")
@click.option("--format", "fmt", type=click.Choice(["table", "json"]), default="table")
def nlp_keywords(repo: Path, since: int, until: int, author: str | None, window_days: int, top_n: int, fmt: str) -> None:
    """Get trending keywords over time."""
    since_dt = datetime.now() - timedelta(days=since)
    until_dt = datetime.now() - timedelta(days=until) if until > 0 else None

    analyzer = NLPAnalyzer()
    trends = analyzer.get_keyword_trends(repo, since=since_dt, until=until_dt, author_email=author, window_days=window_days, top_n=top_n)

    if fmt == "json":
        console.print(json.dumps([t.to_dict() for t in trends], indent=2, default=str))
        return

    if not trends:
        console.print("[yellow]No keyword trends found.[/yellow]")
        return

    table = Table(title=f"Keyword Trends for {repo} (top {top_n}, window={window_days}d)")
    table.add_column("Keyword", style="cyan", width=20)
    table.add_column("Windows", justify="right", style="green")
    table.add_column("Peak TF-IDF", justify="right", style="yellow")
    table.add_column("Recent Trend", style="white", width=40)

    for trend in trends:
        # Show recent windows
        recent = trend.windows[-3:] if len(trend.windows) >= 3 else trend.windows
        trend_str = " → ".join(f"{w['count']}({w['tf_idf']:.3f})" for w in recent)
        max_tfidf = max(w["tf_idf"] for w in trend.windows) if trend.windows else 0
        table.add_row(
            trend.keyword,
            str(len(trend.windows)),
            f"{max_tfidf:.3f}",
            trend_str,
        )
    console.print(table)


# Productivity Commands

@main.command()
@click.argument("repo", type=click.Path(exists=True, path_type=Path), default=".")
@click.option("--author", type=str, default=None, help="Filter by author email")
@click.option("--since", type=int, default=30, help="Days back to analyze")
@click.option("--until", type=int, default=0, help="Days back to stop (0 = now)")
@click.option("--work-start", type=int, default=9, help="Work hours start (0-23)")
@click.option("--work-end", type=int, default=17, help="Work hours end (0-23)")
@click.option("--format", "fmt", type=click.Choice(["table", "json", "summary"]), default="table")
def productivity(repo: Path, author: str | None, since: int, until: int, work_start: int, work_end: int, fmt: str) -> None:
    """Analyze productivity metrics: active days, time distribution, rhythm, burnout risk."""
    since_dt = datetime.now() - timedelta(days=since)
    until_dt = datetime.now() - timedelta(days=until) if until > 0 else None

    analyzer = ProductivityAnalyzer()
    with Progress(SpinnerColumn(), TextColumn("[progress.description]{task.description}"), console=console) as progress:
        task = progress.add_task("Analyzing productivity...", total=None)
        try:
            metrics = analyzer.analyze(
                repo_path=repo,
                author_email=author,
                since=since_dt,
                until=until_dt,
                work_hours_start=work_start,
                work_hours_end=work_end,
            )
        except ValueError as e:
            console.print(f"[red]Error:[/red] {e}")
            return
        progress.update(task, completed=True)

    if fmt == "json":
        console.print(json.dumps(metrics.to_dict(), indent=2, default=str))
        return

    if fmt == "summary":
        risk = metrics.burnout_risk
        rhythm = metrics.work_rhythm
        console.print(Panel.fit(
            f"[bold]Author:[/bold] {metrics.author_name} <{metrics.author_email}>\n"
            f"[bold]Period:[/bold] {metrics.period_start.strftime('%Y-%m-%d')} to {metrics.period_end.strftime('%Y-%m-%d')} ({metrics.analysis_period_days} days)\n"
            f"[bold]Total Commits:[/bold] {metrics.total_commits}\n"
            f"[bold]Active Days:[/bold] {metrics.active_days} ({metrics.commits_per_active_day:.1f} commits/day)\n"
            f"[bold]Burnout Risk:[/bold] [{_risk_color(risk.risk_level)}]{risk.risk_level.upper()}[/{_risk_color(risk.risk_level)}] ({risk.risk_score:.0%})\n"
            f"[bold]Work Hours Adherence:[/bold] {rhythm.work_hours_adherence:.1f}%\n"
            f"[bold]Current Streak:[/bold] {rhythm.current_streak} days\n"
            f"[bold]Weekend Ratio:[/bold] {rhythm.weekend_commit_ratio:.0%}",
            title=f"Productivity Summary for {repo}",
            border_style="cyan",
        ))
        return

    # Table format - overview
    console.print(Panel.fit(
        f"[bold]Author:[/bold] {metrics.author_name} <{metrics.author_email}>\n"
        f"[bold]Period:[/bold] {metrics.period_start.strftime('%Y-%m-%d')} to {metrics.period_end.strftime('%Y-%m-%d')} ({metrics.analysis_period_days} days)\n"
        f"[bold]Total Commits:[/bold] {metrics.total_commits}\n"
        f"[bold]Insertions:[/bold] {metrics.total_insertions}  [bold]Deletions:[/bold] {metrics.total_deletions}\n"
        f"[bold]Active Days:[/bold] {metrics.active_days}  [bold]Commits/Day:[/bold] {metrics.commits_per_active_day:.1f}",
        title=f"Productivity Overview for {repo}",
        border_style="cyan",
    ))

    # Time distribution
    td = metrics.time_distribution
    console.print(Panel.fit(
        f"[bold]Peak Hour:[/bold] {td.peak_hour}:00 ({td.peak_count} commits)\n"
        f"[bold]Work Hours ({work_start}:00-{work_end}:00):[/bold] {td.work_hours_pct:.1f}%\n"
        f"[bold]Late Night (after {analyzer.config.late_night_threshold}:00 or before {analyzer.config.early_morning_threshold}:00):[/bold] {td.late_night_pct:.1f}%",
        title="Time of Day Distribution",
        border_style="green",
    ))

    # Work rhythm
    rhythm = metrics.work_rhythm
    console.print(Panel.fit(
        f"[bold]Daily Regularity:[/bold] {rhythm.daily_regularity:.0%}\n"
        f"[bold]Weekly Regularity:[/bold] {rhythm.weekly_regularity:.0%}\n"
        f"[bold]Hourly Regularity:[/bold] {rhythm.hourly_regularity:.0%}\n"
        f"[bold]Current Streak:[/bold] {rhythm.current_streak} days\n"
        f"[bold]Longest Streak:[/bold] {rhythm.longest_streak} days\n"
        f"[bold]Weekday Avg Commits:[/bold] {rhythm.weekday_avg_commits:.1f}\n"
        f"[bold]Weekend Avg Commits:[/bold] {rhythm.weekend_avg_commits:.1f}\n"
        f"[bold]Work Hours Adherence:[/bold] {rhythm.work_hours_adherence:.1f}%",
        title="Work Rhythm",
        border_style="blue",
    ))

    # Burnout risk
    risk = metrics.burnout_risk
    risk_color = _risk_color(risk.risk_level)
    console.print(Panel.fit(
        f"[{risk_color}][bold]Risk Level:[/bold] {risk.risk_level.upper()} ({risk.risk_score:.0%})[/{risk_color}]\n"
        f"[bold]Late Night Ratio:[/bold] {risk.late_night_ratio:.0%}\n"
        f"[bold]Weekend Ratio:[/bold] {risk.weekend_ratio:.0%}\n"
        f"[bold]Streak Broken:[/bold] {risk.streak_broken_days} days\n"
        f"[bold]Avg Daily Commits:[/bold] {risk.avg_daily_commits:.1f}\n"
        f"[bold]Max Daily Commits:[/bold] {risk.max_daily_commits}\n"
        f"[bold]Velocity Change:[/bold] {risk.commit_velocity_change:.2f}x",
        title="Burnout Risk Assessment",
        border_style=risk_color,
    ))

    # Factors table
    if risk.factors:
        table = Table(title="Risk Factors")
        table.add_column("Factor", style="cyan")
        table.add_column("Contribution", justify="right", style="red")
        table.add_column("Weight", justify="right")
        weight_map = {
            "late_night": analyzer.config.weight_late_night,
            "weekend": analyzer.config.weight_weekend,
            "streak_broken": analyzer.config.weight_streak_broken,
            "velocity_drop": analyzer.config.weight_velocity_drop,
            "high_intensity": analyzer.config.weight_high_intensity,
        }
        for factor, contrib in risk.factors.items():
            weight = weight_map.get(factor, 0)
            table.add_row(factor.replace("_", " ").title(), f"{contrib:.0%}", f"{weight:.0%}")
        console.print(table)

    # Recommendations
    if risk.recommendations:
        console.print()
        for i, rec in enumerate(risk.recommendations, 1):
            console.print(f"  {i}. {rec}")

    # Active days table (last 14 days)
    if metrics.active_days_list:
        table = Table(title="Recent Active Days (Last 14)")
        table.add_column("Date", style="cyan")
        table.add_column("Commits", justify="right")
        table.add_column("+/-", justify="right")
        table.add_column("Hours", style="dim")
        table.add_column("Weekend", justify="center")

        recent_days = metrics.active_days_list[-14:]
        for d in recent_days:
            hours_str = ", ".join(f"{h}:00" for h in d.active_hours)
            weekend_marker = "[yellow]✓[/yellow]" if d.is_weekend else ""
            table.add_row(
                d.date.strftime("%Y-%m-%d"),
                str(d.commit_count),
                f"+{d.insertions}/-{d.deletions}",
                hours_str,
                weekend_marker,
            )
        console.print(table)


@main.command()
@click.argument("repo", type=click.Path(exists=True, path_type=Path), default=".")
@click.option("--author", type=str, default=None, help="Filter by author email")
@click.option("--since", type=int, default=30, help="Days back to analyze")
@click.option("--until", type=int, default=0, help="Days back to stop (0 = now)")
@click.option("--work-start", type=int, default=9, help="Work hours start (0-23)")
@click.option("--work-end", type=int, default=17, help="Work hours end (0-23)")
@click.option("--format", "fmt", type=click.Choice(["table", "json", "summary"]), default="table")
def burnout_risk(repo: Path, author: str | None, since: int, until: int, work_start: int, work_end: int, fmt: str) -> None:
    """Show burnout risk assessment for a repository/author."""
    since_dt = datetime.now() - timedelta(days=since)
    until_dt = datetime.now() - timedelta(days=until) if until > 0 else None

    analyzer = ProductivityAnalyzer()
    with Progress(SpinnerColumn(), TextColumn("[progress.description]{task.description}"), console=console) as progress:
        task = progress.add_task("Assessing burnout risk...", total=None)
        try:
            risk = analyzer.get_burnout_risk(
                repo_path=repo,
                author_email=author,
                since=since_dt,
                until=until_dt,
            )
        except ValueError as e:
            console.print(f"[red]Error:[/red] {e}")
            return
        progress.update(task, completed=True)

    if fmt == "json":
        console.print(json.dumps(risk.to_dict(), indent=2, default=str))
        return

    if fmt == "summary":
        risk_color = _risk_color(risk.risk_level)
        console.print(Panel.fit(
            f"[{risk_color}][bold]Risk Level:[/bold] {risk.risk_level.upper()} ({risk.risk_score:.0%})[/{risk_color}]\n"
            f"[bold]Late Night Ratio:[/bold] {risk.late_night_ratio:.0%}\n"
            f"[bold]Weekend Ratio:[/bold] {risk.weekend_ratio:.0%}\n"
            f"[bold]Streak Broken:[/bold] {risk.streak_broken_days} days\n"
            f"[bold]Velocity Change:[/bold] {risk.commit_velocity_change:.2f}x",
            title=f"Burnout Risk for {repo}",
            border_style=risk_color,
        ))
        return

    # Table format
    risk_color = _risk_color(risk.risk_level)
    console.print(Panel.fit(
        f"[{risk_color}][bold]Burnout Risk Level:[/bold] {risk.risk_level.upper()} ({risk.risk_score:.0%})[/{risk_color}]",
        title=f"Burnout Risk Assessment for {repo}",
        border_style=risk_color,
    ))

    # Metrics panel
    console.print(Panel.fit(
        f"[bold]Late Night Ratio:[/bold] {risk.late_night_ratio:.0%} (commits after {analyzer.config.late_night_threshold}:00 or before {analyzer.config.early_morning_threshold}:00)\n"
        f"[bold]Weekend Ratio:[/bold] {risk.weekend_ratio:.0%}\n"
        f"[bold]Days Since Last Commit:[/bold] {risk.streak_broken_days}\n"
        f"[bold]Avg Daily Commits:[/bold] {risk.avg_daily_commits:.1f}\n"
        f"[bold]Max Daily Commits:[/bold] {risk.max_daily_commits}\n"
        f"[bold]Velocity Change (recent/earlier):[/bold] {risk.commit_velocity_change:.2f}x",
        title="Key Metrics",
        border_style="cyan",
    ))

    # Factors table
    if risk.factors:
        table = Table(title="Risk Factors")
        table.add_column("Factor", style="cyan")
        table.add_column("Contribution", justify="right", style="red")
        table.add_column("Weight", justify="right")
        weight_map = {
            "late_night": analyzer.config.weight_late_night,
            "weekend": analyzer.config.weight_weekend,
            "streak_broken": analyzer.config.weight_streak_broken,
            "velocity_drop": analyzer.config.weight_velocity_drop,
            "high_intensity": analyzer.config.weight_high_intensity,
        }
        for factor, contrib in risk.factors.items():
            weight = weight_map.get(factor, 0)
            table.add_row(factor.replace("_", " ").title(), f"{contrib:.0%}", f"{weight:.0%}")
        console.print(table)

    # Recommendations
    console.print()
    console.print("[bold]Recommendations:[/bold]")
    for i, rec in enumerate(risk.recommendations, 1):
        console.print(f"  {i}. {rec}")


def _risk_color(level: str) -> str:
    """Get color for risk level."""
    return {
        "low": "green",
        "moderate": "yellow",
        "high": "orange3",
        "critical": "red",
    }.get(level, "white")


# AI Code Classification Commands

@main.command()
@click.argument("file", type=click.Path(exists=True, path_type=Path))
@click.option("--model", type=click.Choice(["codebert", "heuristic", "ensemble"]), default="ensemble", help="Model to use for classification")
@click.option("--codebert-weight", type=float, default=0.7, help="Weight for CodeBERT in ensemble (0-1)")
@click.option("--model-path", type=click.Path(path_type=Path), default=None, help="Path to fine-tuned CodeBERT model")
@click.option("--format", "fmt", type=click.Choice(["table", "json", "summary"]), default="table")
def ai_classify(file: Path, model: str, codebert_weight: float, model_path: Path | None, fmt: str) -> None:
    """Classify a file using AI code classifier (CodeBERT/ensemble)."""
    config = CodeBERTConfig()
    if model_path:
        config.model_path = str(model_path)

    ai_classifier = AICodeClassifier(config)

    with Progress(SpinnerColumn(), TextColumn("[progress.description]{task.description}"), console=console) as progress:
        task = progress.add_task(f"Classifying with {model}...", total=None)
        results = ai_classifier.predict_file(file, model, codebert_weight)
        progress.update(task, completed=True)

    ai_classifier.save_attributions(results)

    if fmt == "json":
        console.print(json.dumps([r.to_dict() for r in results], indent=2, default=str))
        return

    if fmt == "summary":
        human = sum(len(r) for r in results if r.label == AttributionLabel.HUMAN)
        ai = sum(len(r) for r in results if r.label != AttributionLabel.HUMAN)
        total = human + ai
        pct = (human / total * 100) if total > 0 else 0
        console.print(f"[green]Human:[/green] {human} lines  [blue]AI:[/blue] {ai} lines  [bold]{pct:.1f}% human[/bold]")
        return

    # Table format
    table = Table(title=f"AI Classification for {file} (model={model})")
    table.add_column("Lines", justify="right")
    table.add_column("Label", justify="center")
    table.add_column("Confidence", justify="right")
    table.add_column("Model", justify="center")

    for r in results:
        color = r.label.color
        table.add_row(
            f"{r.start_line}-{r.end_line}",
            f"[{color}]{r.label.value}[/{color}]",
            f"{r.confidence:.0%}",
            r.model_used,
        )

    console.print(table)

    human = sum(len(r) for r in results if r.label == AttributionLabel.HUMAN)
    ai = sum(len(r) for r in results if r.label != AttributionLabel.HUMAN)
    total = human + ai
    pct = (human / total * 100) if total > 0 else 0
    console.print(f"\n[bold]Total:[/bold] Human={human}, AI={ai} ({pct:.1f}% human)")


@main.command()
@click.option("--data-dir", type=click.Path(exists=True, path_type=Path), required=True, help="Directory with training data")
@click.option("--epochs", type=int, default=3, help="Number of training epochs")
@click.option("--batch-size", type=int, default=16, help="Batch size")
@click.option("--model-name", type=str, default="microsoft/codebert-base", help="Base model name")
@click.option("--model-path", type=click.Path(path_type=Path), required=True, help="Path to save fine-tuned model")
@click.option("--learning-rate", type=float, default=2e-5, help="Learning rate")
@click.option("--max-length", type=int, default=512, help="Max sequence length")
def train_classifier(data_dir: Path, epochs: int, batch_size: int, model_name: str, model_path: Path, learning_rate: float, max_length: int) -> None:
    """Train CodeBERT classifier on labeled data."""
    config = CodeBERTConfig(
        model_name=model_name,
        learning_rate=learning_rate,
        max_length=max_length,
        model_path=str(model_path),
    )

    ai_classifier = AICodeClassifier(config)

    with Progress(SpinnerColumn(), TextColumn("[progress.description]{task.description}"), console=console) as progress:
        task = progress.add_task("Training CodeBERT classifier...", total=None)
        try:
            metrics = ai_classifier.train_classifier(data_dir, epochs, batch_size)
            progress.update(task, completed=True)
        except Exception as e:
            progress.update(task, completed=True)
            console.print(f"[red]Training failed:[/red] {e}")
            return

    console.print(Panel.fit(
        f"[bold]Accuracy:[/bold] {metrics.accuracy:.4f}\n"
        f"[bold]Macro F1:[/bold] {metrics.macro_f1:.4f}\n"
        f"[bold]Training Samples:[/bold] {metrics.training_samples}\n"
        f"[bold]Validation Samples:[/bold] {metrics.validation_samples}\n"
        f"[bold]Epochs:[/bold] {metrics.epochs_trained}\n"
        f"[bold]Training Time:[/bold] {metrics.training_time_seconds:.1f}s\n"
        f"[bold]Model Saved:[/bold] {metrics.model_path}",
        title="Training Complete",
        border_style="green",
    ))

    # Per-class metrics table
    table = Table(title="Per-Class Metrics")
    table.add_column("Class", style="cyan")
    table.add_column("Precision", justify="right")
    table.add_column("Recall", justify="right")
    table.add_column("F1", justify="right")

    for label in ["human", "ai-generated", "ai-modified", "ambiguous"]:
        table.add_row(
            label,
            f"{metrics.precision.get(label, 0):.4f}",
            f"{metrics.recall.get(label, 0):.4f}",
            f"{metrics.f1.get(label, 0):.4f}",
        )
    console.print(table)

    # Confusion matrix
    if metrics.confusion_matrix:
        table = Table(title="Confusion Matrix")
        table.add_column("", style="cyan")
        for label in ["human", "ai-generated", "ai-modified", "ambiguous"]:
            table.add_column(label, justify="right")

        labels = ["human", "ai-generated", "ai-modified", "ambiguous"]
        for i, row in enumerate(metrics.confusion_matrix):
            table.add_row(labels[i], *[str(v) for v in row])
        console.print(table)


@main.command()
@click.option("--model-path", type=click.Path(exists=True, path_type=Path), required=True, help="Path to trained model")
def model_metrics(model_path: Path) -> None:
    """Show metrics for a trained model."""
    config = CodeBERTConfig(model_path=str(model_path))
    ai_classifier = AICodeClassifier(config)
    metrics = ai_classifier.get_model_metrics()

    if not metrics:
        console.print("[yellow]No metrics found for this model.[/yellow]")
        return

    console.print(Panel.fit(
        f"[bold]Accuracy:[/bold] {metrics.accuracy:.4f}\n"
        f"[bold]Macro F1:[/bold] {metrics.macro_f1:.4f}\n"
        f"[bold]Training Samples:[/bold] {metrics.training_samples}\n"
        f"[bold]Validation Samples:[/bold] {metrics.validation_samples}\n"
        f"[bold]Epochs:[/bold] {metrics.epochs_trained}\n"
        f"[bold]Training Time:[/bold] {metrics.training_time_seconds:.1f}s\n"
        f"[bold]Model Path:[/bold] {metrics.model_path}\n"
        f"[bold]Trained:[/bold] {metrics.timestamp.strftime('%Y-%m-%d %H:%M:%S')}",
        title="Model Metrics",
        border_style="cyan",
    ))

    # Per-class metrics table
    table = Table(title="Per-Class Metrics")
    table.add_column("Class", style="cyan")
    table.add_column("Precision", justify="right")
    table.add_column("Recall", justify="right")
    table.add_column("F1", justify="right")

    for label in ["human", "ai-generated", "ai-modified", "ambiguous"]:
        table.add_row(
            label,
            f"{metrics.precision.get(label, 0):.4f}",
            f"{metrics.recall.get(label, 0):.4f}",
            f"{metrics.f1.get(label, 0):.4f}",
        )
    console.print(table)


# Dashboard Commands

@main.group()
def dashboard() -> None:
    """Web dashboard for CodeDNA analytics."""
    pass


@dashboard.command("serve")
@click.option("--host", default="0.0.0.0", help="Host to bind to")
@click.option("--port", default=8080, help="Port to listen on")
@click.option("--cors-origins", default=None, help="Comma-separated CORS origins")
@click.option("--no-websocket", is_flag=True, help="Disable WebSocket support")
@click.option("--log-level", default="info", type=click.Choice(["debug", "info", "warning", "error"]), help="Log level")
def dashboard_serve(host: str, port: int, cors_origins: str | None, no_websocket: bool, log_level: str) -> None:
    """Start the dashboard web server."""
    import asyncio

    cors_list = cors_origins.split(",") if cors_origins else None

    async def run():
        result = await start_dashboard_server(
            host=host,
            port=port,
            cors_origins=cors_list,
            enable_websocket=not no_websocket,
            log_level=log_level,
        )
        if result["success"]:
            console.print(f"[green]✓[/green] Dashboard server started at [bold]{result['url']}[/bold]")
            console.print("Press Ctrl+C to stop")
            # Keep running
            try:
                while True:
                    await asyncio.sleep(3600)
            except KeyboardInterrupt:
                console.print("\n[yellow]Stopping server...[/yellow]")
                await stop_dashboard_server()
                console.print("[green]✓[/green] Server stopped")
        else:
            console.print(f"[red]✗[/red] Failed to start server: {result.get('error')}")

    asyncio.run(run())


@dashboard.command("stop")
def dashboard_stop() -> None:
    """Stop the dashboard server."""
    import asyncio

    async def run():
        result = await stop_dashboard_server()
        if result["success"]:
            console.print("[green]✓[/green] Dashboard server stopped")
        else:
            console.print(f"[yellow]![/yellow] {result.get('error', 'Server not running')}")

    asyncio.run(run())


@dashboard.command("status")
def dashboard_status() -> None:
    """Show dashboard server status."""
    status = get_dashboard_status()
    if status["running"]:
        config = status["config"]
        console.print(Panel.fit(
            f"[green]Running[/green]\n"
            f"Host: {config['host']}\n"
            f"Port: {config['port']}\n"
            f"WebSocket: {config['enable_websocket']}\n"
            f"Log Level: {config['log_level']}",
            title="Dashboard Status",
            border_style="green",
        ))
    else:
        console.print(Panel.fit(
            "[yellow]Not running[/yellow]",
            title="Dashboard Status",
            border_style="yellow",
        ))


# GitHub Integration Commands

@main.group()
def github() -> None:
    """GitHub API integration commands."""
    pass


@github.command("auth")
@click.option("--token", type=str, default=None, help="GitHub Personal Access Token (or set GITHUB_TOKEN env)")
@click.option("--token-env", type=str, default="GITHUB_TOKEN", help="Environment variable name for token")
@click.option("--auth-type", type=click.Choice(["pat", "oauth"]), default="pat", help="Authentication type")
def github_auth(token: str | None, token_env: str, auth_type: str) -> None:
    """Configure and test GitHub authentication."""
    import os

    if token:
        os.environ[token_env] = token
        console.print(f"[green]✓[/green] Token stored in {token_env}")
    elif not os.environ.get(token_env):
        console.print(f"[yellow]No token provided and {token_env} not set[/yellow]")
        console.print("Use --token or set the environment variable")
        return

    auth = GitHubAuth(
        auth_type=GitHubAuthType(auth_type),
        token=token,
        token_env=token_env,
    )

    with Progress(SpinnerColumn(), TextColumn("[progress.description]{task.description}"), console=console) as progress:
        task = progress.add_task("Testing GitHub connection...", total=None)
        try:
            with GitHubClientSync(auth) as client:
                result = client.test_connection()
            progress.update(task, completed=True)
        except Exception as e:
            progress.update(task, completed=True)
            console.print(f"[red]✗[/red] Connection failed: {e}")
            return

    if result.get("success"):
        console.print(Panel.fit(
            f"[green]✓ Connected[/green]\n"
            f"User: {result.get('user')}\n"
            f"User ID: {result.get('user_id')}",
            title="GitHub Authentication",
            border_style="green",
        ))
    else:
        console.print(Panel.fit(
            f"[red]✗ Failed[/red]\n"
            f"Error: {result.get('error')}",
            title="GitHub Authentication",
            border_style="red",
        ))


@github.command("rate-limit")
@click.option("--token", type=str, default=None, help="GitHub Personal Access Token (or set GITHUB_TOKEN env)")
@click.option("--token-env", type=str, default="GITHUB_TOKEN", help="Environment variable name for token")
def github_rate_limit(token: str | None, token_env: str) -> None:
    """Check GitHub API rate limit status."""
    import os

    if token:
        os.environ[token_env] = token
    elif not os.environ.get(token_env):
        console.print(f"[yellow]No token provided and {token_env} not set[/yellow]")
        return

    auth = GitHubAuth(token=token, token_env=token_env)

    with Progress(SpinnerColumn(), TextColumn("[progress.description]{task.description}"), console=console) as progress:
        task = progress.add_task("Fetching rate limit...", total=None)
        try:
            with GitHubClientSync(auth) as client:
                rate_limit = client.get_rate_limit()
            progress.update(task, completed=True)
        except Exception as e:
            progress.update(task, completed=True)
            console.print(f"[red]✗[/red] Failed to get rate limit: {e}")
            return

    if rate_limit:
        status_color = "green" if not rate_limit.is_exhausted else "red"
        console.print(Panel.fit(
            f"[{status_color}]Limit:[/{status_color}] {rate_limit.limit}\n"
            f"[{status_color}]Remaining:[/{status_color}] {rate_limit.remaining}\n"
            f"[{status_color}]Used:[/{status_color}] {rate_limit.used}\n"
            f"[{status_color}]Reset in:[/{status_color}] {rate_limit.reset_seconds:.0f}s\n"
            f"[{status_color}]Resource:[/{status_color}] {rate_limit.resource}\n"
            f"[{status_color}]Exhausted:[/{status_color}] {rate_limit.is_exhausted}",
            title="GitHub API Rate Limit",
            border_style=status_color,
        ))
    else:
        console.print("[yellow]No rate limit data available[/yellow]")


@github.command("collect")
@click.argument("repo", type=str, required=True)
@click.option("--since", type=str, default=None, help="Start date (ISO format, e.g., 2024-01-01)")
@click.option("--until", type=str, default=None, help="End date (ISO format, e.g., 2024-12-31)")
@click.option("--token", type=str, default=None, help="GitHub Personal Access Token (or set GITHUB_TOKEN env)")
@click.option("--token-env", type=str, default="GITHUB_TOKEN", help="Environment variable name for token")
@click.option("--types", type=str, default="commits,prs,issues,reviews", help="Comma-separated data types to collect")
@click.option("--format", "fmt", type=click.Choice(["table", "json", "summary"]), default="table")
def github_collect(repo: str, since: str | None, until: str | None, token: str | None, token_env: str, types: str, fmt: str) -> None:
    """Collect data from a GitHub repository."""
    import os
    from datetime import datetime

    if "/" not in repo:
        console.print("[red]Error:[/red] Repository must be in format owner/name")
        return

    owner, name = repo.split("/", 1)

    if token:
        os.environ[token_env] = token
    elif not os.environ.get(token_env):
        console.print(f"[yellow]No token provided and {token_env} not set[/yellow]")
        return

    # Parse dates
    since_dt = None
    until_dt = None
    if since:
        try:
            since_dt = datetime.fromisoformat(since.replace("Z", "+00:00"))
        except ValueError:
            console.print(f"[red]Invalid since date format: {since}[/red]")
            return
    if until:
        try:
            until_dt = datetime.fromisoformat(until.replace("Z", "+00:00"))
        except ValueError:
            console.print(f"[red]Invalid until date format: {until}[/red]")
            return

    data_types = [t.strip() for t in types.split(",")]

    auth = GitHubAuth(token=token, token_env=token_env)

    with Progress(SpinnerColumn(), TextColumn("[progress.description]{task.description}"), console=console) as progress:
        task = progress.add_task(f"Collecting data from {owner}/{name}...", total=None)
        try:
            with GitHubClientSync(auth) as client:
                result = client.collect_repo_data(
                    owner=owner,
                    name=name,
                    since=since_dt,
                    until=until_dt,
                    data_types=data_types,
                )
            progress.update(task, completed=True)
        except Exception as e:
            progress.update(task, completed=True)
            console.print(f"[red]✗[/red] Collection failed: {e}")
            return

    if fmt == "json":
        console.print(json.dumps(result, indent=2, default=str))
        return

    # Show summary
    if fmt == "summary":
        commits_count = len(result.get("commits", [])) if isinstance(result.get("commits"), list) else 0
        prs_count = len(result.get("prs", [])) if isinstance(result.get("prs"), list) else 0
        issues_count = len(result.get("issues", [])) if isinstance(result.get("issues"), list) else 0
        reviews_count = len(result.get("reviews", [])) if isinstance(result.get("reviews"), list) else 0

        console.print(Panel.fit(
            f"[bold]Repository:[/bold] {owner}/{name}\n"
            f"[bold]Commits:[/bold] {commits_count}\n"
            f"[bold]Pull Requests:[/bold] {prs_count}\n"
            f"[bold]Issues:[/bold] {issues_count}\n"
            f"[bold]Reviews:[/bold] {reviews_count}",
            title="Collection Summary",
            border_style="cyan",
        ))
        return

    # Table format - show each data type
    if "commits" in result and isinstance(result["commits"], list) and result["commits"]:
        table = Table(title=f"Commits ({len(result['commits'])})")
        table.add_column("SHA", style="cyan", width=10)
        table.add_column("Message", style="white", width=50)
        table.add_column("Author", style="yellow", width=20)
        table.add_column("Date", style="green", width=16)
        table.add_column("+/-", justify="right", width=12)

        for c in result["commits"][:20]:
            msg = c.get("message", "")[:60]
            if len(c.get("message", "")) > 60:
                msg += "..."
            stats = c.get("stats", {})
            table.add_row(
                c.get("sha", "")[:8],
                msg,
                c.get("author_name", "")[:18],
                c.get("author_date", "")[:16].replace("T", " "),
                f"+{stats.get('additions', 0)}/-{stats.get('deletions', 0)}",
            )
        console.print(table)

    if "prs" in result and isinstance(result["prs"], list) and result["prs"]:
        table = Table(title=f"Pull Requests ({len(result['prs'])})")
        table.add_column("#", justify="right", style="cyan", width=6)
        table.add_column("Title", style="white", width=50)
        table.add_column("State", style="yellow", width=10)
        table.add_column("Author", style="green", width=18)
        table.add_column("Created", style="blue", width=16)
        table.add_column("+/-", justify="right", width=12)

        for p in result["prs"][:20]:
            title = p.get("title", "")[:60]
            if len(p.get("title", "")) > 60:
                title += "..."
            table.add_row(
                str(p.get("number", 0)),
                title,
                p.get("state", ""),
                p.get("author_login", "")[:16],
                p.get("created_at", "")[:16].replace("T", " "),
                f"+{p.get('additions', 0)}/-{p.get('deletions', 0)}",
            )
        console.print(table)

    if "issues" in result and isinstance(result["issues"], list) and result["issues"]:
        table = Table(title=f"Issues ({len(result['issues'])})")
        table.add_column("#", justify="right", style="cyan", width=6)
        table.add_column("Title", style="white", width=50)
        table.add_column("State", style="yellow", width=10)
        table.add_column("Author", style="green", width=18)
        table.add_column("Created", style="blue", width=16)
        table.add_column("Labels", style="dim", width=25)

        for i in result["issues"][:20]:
            title = i.get("title", "")[:60]
            if len(i.get("title", "")) > 60:
                title += "..."
            labels = ", ".join(i.get("labels", [])[:3])
            table.add_row(
                str(i.get("number", 0)),
                title,
                i.get("state", ""),
                i.get("author_login", "")[:16],
                i.get("created_at", "")[:16].replace("T", " "),
                labels,
            )
        console.print(table)

    if "reviews" in result and isinstance(result["reviews"], list) and result["reviews"]:
        table = Table(title=f"Reviews ({len(result['reviews'])})")
        table.add_column("PR #", justify="right", style="cyan", width=6)
        table.add_column("Reviewer", style="yellow", width=18)
        table.add_column("State", style="green", width=15)
        table.add_column("Submitted", style="blue", width=16)
        table.add_column("Body", style="dim", width=40)

        for r in result["reviews"][:20]:
            body = r.get("body", "")[:50]
            if len(r.get("body", "")) > 50:
                body += "..."
            table.add_row(
                str(r.get("pr_number", 0)),
                r.get("reviewer_login", "")[:16],
                r.get("state", ""),
                r.get("submitted_at", "")[:16].replace("T", " "),
                body,
            )
        console.print(table)

    # Rate limit info
    if "rate_limit" in result and result["rate_limit"]:
        rl = result["rate_limit"]
        console.print(f"\n[dim]Rate Limit: {rl.get('remaining', 0)}/{rl.get('limit', 0)} remaining (resets in {rl.get('reset_seconds', 0):.0f}s)[/dim]")


@github.command("repos")
@click.option("--token", type=str, default=None, help="GitHub Personal Access Token (or set GITHUB_TOKEN env)")
@click.option("--token-env", type=str, default="GITHUB_TOKEN", help="Environment variable name for token")
@click.option("--owner", type=str, default=None, help="Organization or username (default: authenticated user)")
@click.option("--per-page", type=int, default=30, help="Results per page")
@click.option("--page", type=int, default=1, help="Page number")
@click.option("--format", "fmt", type=click.Choice(["table", "json"]), default="table")
def github_repos(token: str | None, token_env: str, owner: str | None, per_page: int, page: int, fmt: str) -> None:
    """List repositories for authenticated user or organization."""
    import os

    if token:
        os.environ[token_env] = token
    elif not os.environ.get(token_env):
        console.print(f"[yellow]No token provided and {token_env} not set[/yellow]")
        return

    auth = GitHubAuth(token=token, token_env=token_env)

    with Progress(SpinnerColumn(), TextColumn("[progress.description]{task.description}"), console=console) as progress:
        task = progress.add_task("Fetching repositories...", total=None)
        try:
            with GitHubClientSync(auth) as client:
                repos = client.list_repos(owner, per_page, page)
            progress.update(task, completed=True)
        except Exception as e:
            progress.update(task, completed=True)
            console.print(f"[red]✗[/red] Failed to list repos: {e}")
            return

    if fmt == "json":
        console.print(json.dumps([r.to_dict() for r in repos], indent=2, default=str))
        return

    if not repos:
        console.print("[yellow]No repositories found[/yellow]")
        return

    table = Table(title=f"Repositories ({'user' if not owner else owner})")
    table.add_column("Name", style="cyan")
    table.add_column("Description", style="dim", width=40)
    table.add_column("Private", justify="center", width=8)
    table.add_column("Language", style="yellow", width=15)
    table.add_column("Stars", justify="right", style="green", width=8)
    table.add_column("Forks", justify="right", width=8)
    table.add_column("Updated", style="blue", width=16)

    for r in repos:
        desc = r.description or ""
        if len(desc) > 40:
            desc = desc[:37] + "..."
        table.add_row(
            r.name,
            desc,
            "✓" if r.private else "",
            r.language or "",
            str(r.stars),
            str(r.forks),
            r.updated_at.strftime("%Y-%m-%d") if r.updated_at else "",
        )
    console.print(table)


if __name__ == "__main__":
    main()
