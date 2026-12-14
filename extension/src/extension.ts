import * as vscode from 'vscode';
import { spawn, ChildProcess } from 'child_process';
import { EditTracker } from './editTracker';
import { StatusBarManager } from './statusBar';
import { GutterDecorations } from './gutterDecorations';
import { IPCClient } from './ipcClient';

let editTracker: EditTracker;
let statusBar: StatusBarManager;
let gutterDecorations: GutterDecorations;
let ipcClient: IPCClient;
let ipcProcess: ChildProcess | null = null;

export function activate(context: vscode.ExtensionContext) {
    console.log('CodeDNA extension activated');

    // Initialize components
    const config = vscode.workspace.getConfiguration('codedna');
    const pythonPath = config.get<string>('pythonPath', 'python');

    ipcClient = new IPCClient(pythonPath);
    editTracker = new EditTracker(ipcClient);
    statusBar = new StatusBarManager(ipcClient);
    gutterDecorations = new GutterDecorations(ipcClient);

    // Handle reconnection
    ipcClient.on('reconnect', () => {
        console.log('CodeDNA: Reconnecting to IPC server...');
        startIPCServer(pythonPath);
    });

    // Track connection state
    ipcClient.on('disconnected', () => {
        console.log('CodeDNA: IPC server disconnected');
    });

    // Wait for connection before initial updates
    ipcClient.once('connected', async () => {
        console.log('CodeDNA: IPC connected, running initial updates');
        if (vscode.window.activeTextEditor) {
            statusBar.update(vscode.window.activeTextEditor.document.uri);
            gutterDecorations.update(vscode.window.activeTextEditor.document.uri);
        }

        // Auto-start dashboard if configured
        if (config.get<boolean>('dashboardAutoStart', false)) {
            try {
                const port = config.get<number>('dashboardPort', 8080);
                await ipcClient.startDashboard('0.0.0.0', port);
                console.log(`CodeDNA: Dashboard auto-started on port ${port}`);
            } catch (err) {
                console.error('CodeDNA: Failed to auto-start dashboard:', err);
            }
        }
    });

    // Start IPC server
    startIPCServer(pythonPath);

    // Register commands
    context.subscriptions.push(
        vscode.commands.registerCommand('codedna.toggleHeaders', async () => {
            const editor = vscode.window.activeTextEditor;
            if (editor) {
                await ipcClient.toggleHeader(editor.document.uri.fsPath);
                vscode.window.showInformationMessage('CodeDNA: Provenance header toggled');
            }
        }),

        vscode.commands.registerCommand('codedna.showReport', async () => {
            const report = await ipcClient.getReport();
            showReportWebview(report, 'Attribution Report', generateReportHTML(report));
        }),

        vscode.commands.registerCommand('codedna.showRatio', async () => {
            const editor = vscode.window.activeTextEditor;
            if (editor) {
                const ratio = await ipcClient.getRatio(editor.document.uri.fsPath);
                vscode.window.showInformationMessage(
                    `CodeDNA: ${ratio.human} human / ${ratio.ai} AI lines (${ratio.human_pct.toFixed(1)}% human)`
                );
            }
        }),

        vscode.commands.registerCommand('codedna.openSettings', () => {
            vscode.commands.executeCommand('workbench.action.openSettings', 'codedna');
        }),

        // Git Analytics commands
        vscode.commands.registerCommand('codedna.gitHistory', async () => {
            const repoPath = getRepoPath();
            if (!repoPath) return;
            const history: any = await ipcClient.getGitHistory(repoPath);
            showReportWebview(history, 'Git History', generateGitHistoryHTML(history));
        }),

        vscode.commands.registerCommand('codedna.gitStats', async () => {
            const repoPath = getRepoPath();
            if (!repoPath) return;
            const stats: any = await ipcClient.getGitStats(repoPath);
            showReportWebview(stats, 'Repository Statistics', generateGitStatsHTML(stats));
        }),

        // Anomaly Detection commands
        vscode.commands.registerCommand('codedna.detectAnomalies', async () => {
            const repoPath = getRepoPath();
            if (!repoPath) return;
            const contamination = config.get<number>('anomalyContamination', 0.1);
            const windowDays = config.get<number>('anomalyWindowDays', 7);

            await vscode.window.withProgress({
                location: vscode.ProgressLocation.Notification,
                title: 'CodeDNA: Detecting anomalies...',
                cancellable: false
            }, async () => {
                await ipcClient.detectAnomalies(repoPath, { contamination, windowDays });
            });

            const summary: any = await ipcClient.getAnomalySummary(repoPath);
            showReportWebview(summary, 'Anomaly Report', generateAnomalyHTML(summary));
        }),

        vscode.commands.registerCommand('codedna.showAnomalyReport', async () => {
            const repoPath = getRepoPath();
            if (!repoPath) return;
            const summary: any = await ipcClient.getAnomalySummary(repoPath);
            showReportWebview(summary, 'Anomaly Report', generateAnomalyHTML(summary));
        }),

        // NLP Analysis commands
        vscode.commands.registerCommand('codedna.nlpAnalyze', async () => {
            const repoPath = getRepoPath();
            if (!repoPath) return;
            const method = config.get<string>('nlpMethod', 'auto');

            let result: any;
            await vscode.window.withProgress({
                location: vscode.ProgressLocation.Notification,
                title: 'CodeDNA: Analyzing commit messages (NLP)...',
                cancellable: false
            }, async () => {
                result = await ipcClient.analyzeCommitMessages(repoPath, 30, 0, undefined, method);
            });

            showReportWebview(result, 'NLP Analysis Report', generateNLPHTML(result));
        }),

        vscode.commands.registerCommand('codedna.nlpTopics', async () => {
            const repoPath = getRepoPath();
            if (!repoPath) return;
            const topics: any = await ipcClient.getTopics(repoPath);
            showReportWebview(topics, 'Discovered Topics', generateTopicsHTML(topics));
        }),

        vscode.commands.registerCommand('codedna.nlpSentiment', async () => {
            const repoPath = getRepoPath();
            if (!repoPath) return;
            const timeline: any = await ipcClient.getSentimentTimeline(repoPath);
            showReportWebview(timeline, 'Sentiment Timeline', generateSentimentHTML(timeline));
        }),

        vscode.commands.registerCommand('codedna.nlpDrift', async () => {
            const repoPath = getRepoPath();
            if (!repoPath) return;
            const drifts: any = await ipcClient.getTopicDrift(repoPath);
            showReportWebview(drifts, 'Topic Drift', generateDriftHTML(drifts));
        }),

        vscode.commands.registerCommand('codedna.nlpKeywords', async () => {
            const repoPath = getRepoPath();
            if (!repoPath) return;
            const trends: any = await ipcClient.getKeywordTrends(repoPath);
            showReportWebview(trends, 'Keyword Trends', generateKeywordsHTML(trends));
        }),

        // Productivity & Burnout Risk commands
        vscode.commands.registerCommand('codedna.productivity', async () => {
            const repoPath = getRepoPath();
            if (!repoPath) return;
            const workStart = config.get<number>('workHoursStart', 9);
            const workEnd = config.get<number>('workHoursEnd', 17);

            let metrics: any;
            await vscode.window.withProgress({
                location: vscode.ProgressLocation.Notification,
                title: 'CodeDNA: Analyzing productivity metrics...',
                cancellable: false
            }, async () => {
                metrics = await ipcClient.getProductivityMetrics(repoPath, undefined, 30, 0, workStart, workEnd);
            });

            showReportWebview(metrics, 'Productivity Metrics', generateProductivityHTML(metrics));
        }),

        vscode.commands.registerCommand('codedna.burnoutRisk', async () => {
            const repoPath = getRepoPath();
            if (!repoPath) return;
            const risk: any = await ipcClient.getBurnoutRisk(repoPath);
            showReportWebview(risk, 'Burnout Risk Assessment', generateBurnoutHTML(risk));
        }),

        // AI Classification commands
        vscode.commands.registerCommand('codedna.aiClassify', async () => {
            const editor = vscode.window.activeTextEditor;
            if (!editor) {
                vscode.window.showErrorMessage('CodeDNA: No active editor to classify');
                return;
            }
            const model = config.get<string>('aiClassifierModel', 'ensemble');
            const weight = config.get<number>('aiClassifierWeight', 0.7);

            let results: any;
            await vscode.window.withProgress({
                location: vscode.ProgressLocation.Notification,
                title: `CodeDNA: Classifying file with ${model}...`,
                cancellable: false
            }, async () => {
                results = await ipcClient.classifyCodeBert(editor.document.uri.fsPath, model, weight);
            });

            gutterDecorations.update(editor.document.uri);
            statusBar.update(editor.document.uri);
            vscode.window.showInformationMessage('CodeDNA: AI classification completed for file');
        }),

        // Dashboard commands
        vscode.commands.registerCommand('codedna.dashboardStart', async () => {
            const port = config.get<number>('dashboardPort', 8080);
            try {
                const res: any = await ipcClient.startDashboard('0.0.0.0', port);
                if (res.success) {
                    vscode.window.showInformationMessage(`CodeDNA: Dashboard started at ${res.url}`);
                } else {
                    vscode.window.showErrorMessage(`CodeDNA: Failed to start dashboard: ${res.error}`);
                }
            } catch (err: any) {
                vscode.window.showErrorMessage(`CodeDNA: Failed to start dashboard: ${err.message}`);
            }
        }),

        vscode.commands.registerCommand('codedna.dashboardStop', async () => {
            try {
                const res: any = await ipcClient.stopDashboard();
                if (res.success) {
                    vscode.window.showInformationMessage('CodeDNA: Dashboard stopped');
                } else {
                    vscode.window.showWarningMessage('CodeDNA: Dashboard not running');
                }
            } catch (err: any) {
                vscode.window.showErrorMessage(`CodeDNA: Failed to stop dashboard: ${err.message}`);
            }
        }),

        vscode.commands.registerCommand('codedna.dashboardOpen', async () => {
            const status: any = await ipcClient.getDashboardStatus();
            if (status.running) {
                vscode.env.openExternal(vscode.Uri.parse(status.url));
            } else {
                const port = config.get<number>('dashboardPort', 8080);
                const res: any = await ipcClient.startDashboard('0.0.0.0', port);
                if (res.success) {
                    vscode.env.openExternal(vscode.Uri.parse(res.url));
                }
            }
        }),

        // GitHub Integration commands
        vscode.commands.registerCommand('codedna.githubAuth', async () => {
            const token = await vscode.window.showInputBox({
                prompt: 'Enter GitHub Personal Access Token',
                password: true,
                placeHolder: 'ghp_...'
            });
            if (token !== undefined) {
                const res: any = await ipcClient.authGithub('pat', token);
                if (res.success) {
                    vscode.window.showInformationMessage(`CodeDNA: Successfully authenticated as GitHub user @${res.user}`);
                } else {
                    vscode.window.showErrorMessage(`CodeDNA: GitHub authentication failed: ${res.error}`);
                }
            }
        }),

        vscode.commands.registerCommand('codedna.githubCollect', async () => {
            const repoInput = await vscode.window.showInputBox({
                prompt: 'Enter GitHub repository (owner/name)',
                placeHolder: 'octocat/Hello-World'
            });
            if (!repoInput || !repoInput.includes('/')) return;

            const [owner, name] = repoInput.split('/');
            let result: any;
            await vscode.window.withProgress({
                location: vscode.ProgressLocation.Notification,
                title: `CodeDNA: Collecting repository data for ${owner}/${name}...`,
                cancellable: false
            }, async () => {
                result = await ipcClient.collectGithubRepo(owner, name);
            });

            if (result.success) {
                showReportWebview(result.data, `GitHub Collection: ${owner}/${name}`, generateGitHubCollectionHTML(result.data));
            } else {
                vscode.window.showErrorMessage(`CodeDNA: GitHub collection failed: ${result.error}`);
            }
        }),

        vscode.commands.registerCommand('codedna.githubRepos', async () => {
            let repos: any;
            await vscode.window.withProgress({
                location: vscode.ProgressLocation.Notification,
                title: 'CodeDNA: Fetching GitHub repositories...',
                cancellable: false
            }, async () => {
                repos = await ipcClient.listGithubRepos();
            });

            showReportWebview({ repos }, 'GitHub Repositories', generateGitHubReposHTML(repos.repos || []));
        })
    );

    // Track document changes
    context.subscriptions.push(
        vscode.workspace.onDidChangeTextDocument(e => {
            if (config.get<boolean>('enabled', true)) {
                editTracker.onDidChangeTextDocument(e);
            }
        })
    );

    // Update decorations on save if auto-write enabled
    context.subscriptions.push(
        vscode.workspace.onDidSaveTextDocument(async doc => {
            if (config.get<boolean>('autoWriteHeaders', false)) {
                await ipcClient.writeHeader(doc.uri.fsPath);
            }
            gutterDecorations.update(doc.uri);
        })
    );

    // Update status bar on editor change
    context.subscriptions.push(
        vscode.window.onDidChangeActiveTextEditor(editor => {
            if (editor) {
                statusBar.update(editor.document.uri);
                gutterDecorations.update(editor.document.uri);
            }
        })
    );

    // Cleanup on deactivate
    context.subscriptions.push({ dispose: () => cleanup() });
}

function getRepoPath(): string | undefined {
    const workspaceFolders = vscode.workspace.workspaceFolders;
    if (!workspaceFolders || workspaceFolders.length === 0) {
        vscode.window.showErrorMessage('CodeDNA: No workspace folder open');
        return undefined;
    }
    return workspaceFolders[0].uri.fsPath;
}

function startIPCServer(pythonPath: string) {
    ipcProcess = spawn(pythonPath, ['-m', 'codedna', 'server'], {
        stdio: ['pipe', 'pipe', 'inherit'],
    });

    ipcProcess.on('error', (err: Error) => {
        console.error('Failed to start IPC server:', err);
        vscode.window.showErrorMessage(`CodeDNA: Failed to start core server: ${err.message}`);
    });

    ipcProcess.on('exit', (code: number) => {
        console.log(`IPC server exited with code ${code}`);
    });

    // Give server time to start
    setTimeout(() => {
        ipcClient.connect(ipcProcess!);
    }, 500);
}

function cleanup() {
    if (ipcProcess) {
        ipcProcess.kill();
        ipcProcess = null;
    }
    ipcClient.disconnect();
    editTracker.dispose();
    statusBar.dispose();
    gutterDecorations.dispose();
}

function showReportWebview(data: any, title: string, htmlContent: string) {
    const panel = vscode.window.createWebviewPanel(
        'codednaReport',
        title,
        vscode.ViewColumn.One,
        { enableScripts: true }
    );

    panel.webview.html = htmlContent;
}

function generateReportHTML(report: any): string {
    const rows = report.attributions?.map((a: any) => `
        <tr>
            <td>${a.file}</td>
            <td>${a.start_line}-${a.end_line}</td>
            <td><span style="color: ${a.label_color}">${a.label}</span></td>
            <td>${(a.confidence * 100).toFixed(0)}%</td>
        </tr>
    `).join('') || '<tr><td colspan="4">No attribution data</td></tr>';

    return baseWebviewHTML(`
        <div class="summary">
            <h2>CodeDNA Attribution Report</h2>
            <p>Human: ${report.human_lines || 0} lines | AI: ${report.ai_lines || 0} lines | ${report.human_pct?.toFixed(1) || 0}% human</p>
            <p>Total Files: ${report.total_files || 0} | Total Attributions: ${report.total_attributions || 0}</p>
        </div>
        <table>
            <thead>
                <tr><th>File</th><th>Lines</th><th>Label</th><th>Confidence</th></tr>
            </thead>
            <tbody>${rows}</tbody>
        </table>
    `, 'Attribution Report');
}

function generateGitHistoryHTML(data: any): string {
    const commits = data.commits || [];
    const rows = commits.map((c: any) => `
        <tr>
            <td><code>${c.sha?.substring(0, 8)}</code></td>
            <td>${c.author_date?.substring(0, 16).replace('T', ' ')}</td>
            <td>${c.author_name}</td>
            <td>${escapeHtml(c.message)}</td>
            <td style="text-align: right;">+${c.insertions}/-${c.deletions}</td>
        </tr>
    `).join('') || '<tr><td colspan="5">No commits found</td></tr>';

    return baseWebviewHTML(`
        <div class="summary">
            <h2>Git Commit History</h2>
            <p>Total Commits: ${commits.length}</p>
        </div>
        <table>
            <thead>
                <tr><th>SHA</th><th>Date</th><th>Author</th><th>Message</th><th style="text-align: right;">Changes</th></tr>
            </thead>
            <tbody>${rows}</tbody>
        </table>
    `, 'Git History');
}

function generateGitStatsHTML(data: any): string {
    const stats = data.repo_stats || {};
    const freq = stats.frequency || {};
    const cc = stats.code_changes || {};

    return baseWebviewHTML(`
        <div class="summary">
            <h2>Repository Statistics</h2>
            <p><b>Repository:</b> ${stats.repo_path || '.'} | <b>Current Branch:</b> ${stats.current_branch || 'main'}</p>
            <p><b>Total Commits:</b> ${stats.commit_count || 0} | <b>Authors:</b> ${stats.author_count || 0}</p>
            <p><b>Commits/Day:</b> ${freq.commits_per_day?.toFixed(2) || 0} | <b>Longest Streak:</b> ${freq.streak_days || 0} days</p>
            <p><b>Files Changed:</b> ${cc.total_files_changed || 0} | <b>Net Change:</b> +${cc.total_insertions || 0}/-${cc.total_deletions || 0}</p>
        </div>
    `, 'Repository Statistics');
}

function generateAnomalyHTML(data: any): string {
    return baseWebviewHTML(`
        <div class="summary">
            <h2>Anomaly Detection Report</h2>
            <p><b>Total Commits:</b> ${data.total_commits || 0} | <b>Total Anomalies:</b> ${data.total_anomalies || 0} (${data.anomaly_rate_pct?.toFixed(2) || 0}%)</p>
            <p><b>Anomalous Windows:</b> ${data.anomalous_windows || 0} (${data.window_anomaly_rate?.toFixed(2) || 0}%)</p>
        </div>
    `, 'Anomaly Report');
}

function generateNLPHTML(data: any): string {
    const summary = data.summary || {};
    const dist = summary.sentiment_distribution || { positive: 0, neutral: 0, negative: 0 };
    const topics = data.topics || [];
    const topicRows = topics.map((t: any) => `
        <tr>
            <td>${t.topic_id}</td>
            <td>${t.label}</td>
            <td>${t.commit_count}</td>
            <td>${t.avg_sentiment?.toFixed(3)}</td>
            <td>${t.keywords?.slice(0, 5).join(', ')}</td>
        </tr>
    `).join('') || '<tr><td colspan="5">No topics found</td></tr>';

    return baseWebviewHTML(`
        <div class="summary">
            <h2>NLP Commit Analysis</h2>
            <p><b>Total Commits Analyzed:</b> ${summary.total_commits || 0}</p>
            <p><b>Average Sentiment:</b> ${summary.avg_sentiment?.toFixed(3) || 0}</p>
            <p><b>Sentiment Distribution:</b> Positive: ${dist.positive}, Neutral: ${dist.neutral}, Negative: ${dist.negative}</p>
        </div>
        <h3>Discovered Topics</h3>
        <table>
            <thead>
                <tr><th>ID</th><th>Label</th><th>Commits</th><th>Sentiment</th><th>Keywords</th></tr>
            </thead>
            <tbody>${topicRows}</tbody>
        </table>
    `, 'NLP Analysis');
}

function generateTopicsHTML(topics: any[]): string {
    const rows = (topics || []).map((t: any) => `
        <tr>
            <td>${t.topic_id}</td>
            <td>${t.label}</td>
            <td>${t.commit_count}</td>
            <td>${t.avg_sentiment?.toFixed(3)}</td>
            <td>${t.keywords?.join(', ')}</td>
        </tr>
    `).join('') || '<tr><td colspan="5">No topics found</td></tr>';

    return baseWebviewHTML(`
        <div class="summary">
            <h2>Topic Modeling</h2>
        </div>
        <table>
            <thead>
                <tr><th>ID</th><th>Label</th><th>Commits</th><th>Sentiment</th><th>Keywords</th></tr>
            </thead>
            <tbody>${rows}</tbody>
        </table>
    `, 'Topics');
}

function generateSentimentHTML(timeline: any[]): string {
    const rows = (timeline || []).map((w: any) => `
        <tr>
            <td>${w.window_start?.substring(0, 10)} to ${w.window_end?.substring(0, 10)}</td>
            <td>${w.commit_count}</td>
            <td>${w.avg_sentiment?.toFixed(3)}</td>
            <td>+${w.sentiment_distribution?.positive} / o${w.sentiment_distribution?.neutral} / -${w.sentiment_distribution?.negative}</td>
        </tr>
    `).join('') || '<tr><td colspan="4">No sentiment timeline data</td></tr>';

    return baseWebviewHTML(`
        <div class="summary">
            <h2>Sentiment Timeline</h2>
        </div>
        <table>
            <thead>
                <tr><th>Window</th><th>Commits</th><th>Sentiment</th><th>Distribution (+/o/-)</th></tr>
            </thead>
            <tbody>${rows}</tbody>
        </table>
    `, 'Sentiment Timeline');
}

function generateDriftHTML(drifts: any[]): string {
    return baseWebviewHTML(`
        <div class="summary">
            <h2>Topic Drift Analysis</h2>
            <p>Tracked ${drifts?.length || 0} topic drifts across windows.</p>
        </div>
    `, 'Topic Drift');
}

function generateKeywordsHTML(trends: any[]): string {
    const rows = (trends || []).map((t: any) => `
        <tr>
            <td><b>${t.keyword}</b></td>
            <td>${t.windows?.length || 0}</td>
            <td>${t.windows?.map((w: any) => `${w.count}(${w.tf_idf?.toFixed(2)})`).join(' → ')}</td>
        </tr>
    `).join('') || '<tr><td colspan="3">No keyword trends found</td></tr>';

    return baseWebviewHTML(`
        <div class="summary">
            <h2>Keyword Trends</h2>
        </div>
        <table>
            <thead>
                <tr><th>Keyword</th><th>Active Windows</th><th>Trend</th></tr>
            </thead>
            <tbody>${rows}</tbody>
        </table>
    `, 'Keyword Trends');
}

function generateProductivityHTML(metrics: any): string {
    const risk = metrics.burnout_risk || {};
    const rhythm = metrics.work_rhythm || {};

    return baseWebviewHTML(`
        <div class="summary">
            <h2>Productivity & Burnout Assessment</h2>
            <p><b>Author:</b> ${metrics.author_name} &lt;${metrics.author_email}&gt;</p>
            <p><b>Period:</b> ${metrics.period_start?.substring(0, 10)} to ${metrics.period_end?.substring(0, 10)} (${metrics.analysis_period_days} days)</p>
            <p><b>Total Commits:</b> ${metrics.total_commits} | <b>Active Days:</b> ${metrics.active_days} (${metrics.commits_per_active_day?.toFixed(1)} commits/day)</p>
            <p><b>Burnout Risk:</b> <span style="color: ${getRiskColor(risk.risk_level)}">${risk.risk_level?.toUpperCase()}</span> (${((risk.risk_score || 0) * 100).toFixed(0)}%)</p>
            <p><b>Work Hours Adherence:</b> ${rhythm.work_hours_adherence?.toFixed(1)}% | <b>Current Streak:</b> ${rhythm.current_streak} days</p>
        </div>
    `, 'Productivity Metrics');
}

function generateBurnoutHTML(risk: any): string {
    return baseWebviewHTML(`
        <div class="summary">
            <h2>Burnout Risk Assessment</h2>
            <p><b>Risk Level:</b> <span style="color: ${getRiskColor(risk.risk_level)}">${risk.risk_level?.toUpperCase()}</span> (${((risk.risk_score || 0) * 100).toFixed(0)}%)</p>
            <p><b>Late Night Ratio:</b> ${((risk.late_night_ratio || 0) * 100).toFixed(0)}% | <b>Weekend Ratio:</b> ${((risk.weekend_ratio || 0) * 100).toFixed(0)}%</p>
            <p><b>Days Since Last Commit:</b> ${risk.streak_broken_days}</p>
        </div>
        <h3>Recommendations</h3>
        <ul>
            ${(risk.recommendations || []).map((r: string) => `<li>${r}</li>`).join('')}
        </ul>
    `, 'Burnout Risk');
}

function generateGitHubCollectionHTML(data: any): string {
    return baseWebviewHTML(`
        <div class="summary">
            <h2>GitHub Collection Summary</h2>
            <p><b>Commits:</b> ${data.commits?.length || 0} | <b>Pull Requests:</b> ${data.prs?.length || 0}</p>
            <p><b>Issues:</b> ${data.issues?.length || 0} | <b>Reviews:</b> ${data.reviews?.length || 0}</p>
        </div>
    `, 'GitHub Collection');
}

function generateGitHubReposHTML(repos: any[]): string {
    const rows = repos.map((r: any) => `
        <tr>
            <td><b>${r.name}</b></td>
            <td>${r.description || ''}</td>
            <td>${r.private ? '🔒' : '🌐'}</td>
            <td>${r.language || ''}</td>
            <td style="text-align: right;">⭐ ${r.stars}</td>
        </tr>
    `).join('') || '<tr><td colspan="5">No repositories found</td></tr>';

    return baseWebviewHTML(`
        <div class="summary">
            <h2>GitHub Repositories</h2>
        </div>
        <table>
            <thead>
                <tr><th>Name</th><th>Description</th><th>Visibility</th><th>Language</th><th style="text-align: right;">Stars</th></tr>
            </thead>
            <tbody>${rows}</tbody>
        </table>
    `, 'GitHub Repositories');
}

function getRiskColor(level: string): string {
    switch (level?.toLowerCase()) {
        case 'low': return '#22c55e';
        case 'moderate': return '#eab308';
        case 'high': return '#f97316';
        case 'critical': return '#ef4444';
        default: return '#888888';
    }
}

function baseWebviewHTML(content: string, title: string): string {
    return `<!DOCTYPE html>
<html>
<head>
    <meta charset="UTF-8">
    <title>${title}</title>
    <style>
        body { font-family: var(--vscode-font-family); padding: 20px; color: var(--vscode-editor-foreground); background: var(--vscode-editor-background); }
        table { width: 100%; border-collapse: collapse; margin-top: 15px; }
        th, td { padding: 8px; text-align: left; border-bottom: 1px solid var(--vscode-panel-border); font-size: 13px; }
        th { color: var(--vscode-foreground); font-weight: 600; }
        .summary { margin-bottom: 20px; padding: 15px; background: var(--vscode-editor-inactiveSelectionBackground); border-radius: 4px; }
        code { background: var(--vscode-textCodeBlock-background); padding: 2px 4px; border-radius: 3px; font-family: var(--vscode-editor-font-family); }
        ul { line-height: 1.6; }
    </style>
</head>
<body>
    ${content}
</body>
</html>`;
}

function escapeHtml(str: string): string {
    if (!str) return '';
    return str.replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;');
}

export function deactivate() {
    cleanup();
}
