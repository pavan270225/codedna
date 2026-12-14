import { spawn, ChildProcess } from 'child_process';
import { EventEmitter } from 'events';
import * as vscode from 'vscode';

interface PendingRequest {
    resolve: (value: unknown) => void;
    reject: (error: Error) => void;
}

interface IPCResponse {
    jsonrpc: string;
    id: number;
    result?: unknown;
    error?: { message: string };
}

/**
 * JSON-RPC client for communicating with the codedna-core IPC server.
 */
export class IPCClient extends EventEmitter {
    private pythonPath: string;
    private process: ChildProcess | null = null;
    private pendingRequests: Map<number, PendingRequest> = new Map();
    private requestId = 0;
    private buffer = '';
    private connected = false;
    private reconnectAttempts = 0;
    private readonly maxReconnectAttempts = 5;
    private readonly baseReconnectDelay = 1000; // ms

    constructor(pythonPath: string) {
        super();
        this.pythonPath = pythonPath;
    }

    connect(proc: ChildProcess) {
        this.process = proc;
        this.buffer = '';
        this.connected = true;
        this.reconnectAttempts = 0;

        proc.stdout?.on('data', (data: Buffer) => {
            this.buffer += data.toString();
            this.processBuffer();
        });

        proc.stderr?.on('data', (data: Buffer) => {
            console.error('CodeDNA IPC stderr:', data.toString());
        });

        proc.on('exit', (code: number) => {
            this.connected = false;
            this.emit('exit', code);
            this.emit('disconnected');
            this.scheduleReconnect();
        });

        proc.on('error', (err: Error) => {
            this.emit('error', err);
            this.scheduleReconnect();
        });

        // Emit connected event after setup
        this.emit('connected');
    }

    private scheduleReconnect() {
        if (this.reconnectAttempts >= this.maxReconnectAttempts) {
            console.error('CodeDNA: Max reconnection attempts reached');
            return;
        }

        this.reconnectAttempts++;
        const delay = this.baseReconnectDelay * Math.pow(2, this.reconnectAttempts - 1);
        console.log(`CodeDNA: Scheduling reconnect attempt ${this.reconnectAttempts} in ${delay}ms`);

        setTimeout(() => {
            if (!this.connected) {
                this.emit('reconnect');
            }
        }, delay);
    }

    private processBuffer() {
        const lines = this.buffer.split('\n');
        this.buffer = lines.pop() || '';

        for (const line of lines) {
            if (!line.trim()) continue;
            try {
                const response: IPCResponse = JSON.parse(line);
                this.handleResponse(response);
            } catch (err) {
                // Ignore non-JSON lines
            }
        }
    }

    private handleResponse(response: IPCResponse) {
        const pending = this.pendingRequests.get(response.id);
        if (!pending) return;

        this.pendingRequests.delete(response.id);

        if (response.error) {
            pending.reject(new Error(response.error.message));
        } else {
            pending.resolve(response.result);
        }
    }

    private async sendRequest(method: string, params: unknown): Promise<unknown> {
        if (!this.connected || !this.process) {
            throw new Error('IPC client not connected');
        }

        const id = ++this.requestId;
        const request = JSON.stringify({ jsonrpc: '2.0', id, method, params });

        return new Promise((resolve, reject) => {
            this.pendingRequests.set(id, { resolve, reject });

            this.process!.stdin?.write(request + '\n', (err: Error | null | undefined) => {
                if (err) {
                    this.pendingRequests.delete(id);
                    reject(err);
                }
            });

            setTimeout(() => {
                if (this.pendingRequests.has(id)) {
                    this.pendingRequests.delete(id);
                    reject(new Error('Request timeout'));
                }
            }, 30000); // 30 second timeout for long-running operations
        });
    }

    // Attribution methods
    async classify(edits: unknown[]): Promise<unknown> {
        return this.sendRequest('classify', { events: edits });
    }

    async getRatio(file: string): Promise<{ human: number; ai: number; human_pct: number }> {
        return this.sendRequest('get_ratio', { file }) as Promise<{ human: number; ai: number; human_pct: number }>;
    }

    async getAttributions(file: string): Promise<Array<{ start_line: number; end_line: number; label: string; confidence: number; source_hint?: string }>> {
        const result = await this.sendRequest('get_attributions', { file }) as { attributions?: Array<{ start_line: number; end_line: number; label: string; confidence: number; source_hint?: string }> };
        return result.attributions || [];
    }

    async getReport(): Promise<unknown> {
        return this.sendRequest('get_status', {});
    }

    async writeHeader(file: string): Promise<void> {
        const attributions = await this.getAttributions(file);
        if (attributions.length === 0) return;

        const regions = attributions.map((a: { start_line: number; end_line: number; label: string; confidence: number; source_hint?: string }) => ({
            start_line: a.start_line,
            end_line: a.end_line,
            label: a.label,
            confidence: a.confidence,
            author: a.source_hint || (a.label !== 'human' ? 'ai' : 'human'),
            rules: [],
        }));

        const header = {
            version: 1,
            regions,
            used_by: ['vscode-extension'],
            rules: [],
        };

        await this.sendRequest('write_header', { file, header });
    }

    async toggleHeader(file: string): Promise<void> {
        await this.writeHeader(file);
    }

    // Git analytics methods
    async getGitHistory(repo: string, sinceDays: number = 30, untilDays: number = 0, author?: string, maxCount?: number): Promise<unknown> {
        const since = new Date(Date.now() - sinceDays * 24 * 60 * 60 * 1000).toISOString();
        const until = untilDays > 0 ? new Date(Date.now() - untilDays * 24 * 60 * 60 * 1000).toISOString() : undefined;
        return this.sendRequest('fetch_git_history', { repo, since, until, author, max_count: maxCount });
    }

    async getGitStats(repo: string, sinceDays: number = 30, untilDays: number = 0, author?: string): Promise<unknown> {
        const since = new Date(Date.now() - sinceDays * 24 * 60 * 60 * 1000).toISOString();
        const until = untilDays > 0 ? new Date(Date.now() - untilDays * 24 * 60 * 60 * 1000).toISOString() : undefined;
        return this.sendRequest('get_repo_stats', { repo, since, until, author });
    }

    // Anomaly detection methods
    async detectAnomalies(repo: string, config?: {
        contamination?: number;
        windowDays?: number;
        lateNightHour?: number;
        burstThreshold?: number;
        gapThresholdDays?: number;
        nEstimators?: number;
        minCommits?: number;
    }, sinceDays?: number, untilDays?: number, author?: string): Promise<unknown> {
        const since = sinceDays ? new Date(Date.now() - sinceDays * 24 * 60 * 60 * 1000).toISOString() : undefined;
        const until = untilDays && untilDays > 0 ? new Date(Date.now() - untilDays * 24 * 60 * 60 * 1000).toISOString() : undefined;
        return this.sendRequest('detect_anomalies', { repo, config, since, until, author });
    }

    async getAnomalySummary(repo: string): Promise<unknown> {
        return this.sendRequest('get_anomaly_summary', { repo });
    }

    async getAnomaliesForAuthor(repo: string, authorEmail: string): Promise<unknown> {
        return this.sendRequest('get_anomalies_for_author', { repo, author_email: authorEmail });
    }

    // NLP analysis methods
    async analyzeCommitMessages(repo: string, sinceDays?: number, untilDays?: number, author?: string, method?: string): Promise<unknown> {
        const since = sinceDays ? new Date(Date.now() - sinceDays * 24 * 60 * 60 * 1000).toISOString() : undefined;
        const until = untilDays && untilDays > 0 ? new Date(Date.now() - untilDays * 24 * 60 * 60 * 1000).toISOString() : undefined;
        return this.sendRequest('analyze_commit_messages', { repo, since, until, author, method });
    }

    async getTopics(repo: string, sinceDays?: number, untilDays?: number, author?: string, numTopics?: number): Promise<unknown> {
        const since = sinceDays ? new Date(Date.now() - sinceDays * 24 * 60 * 60 * 1000).toISOString() : undefined;
        const until = untilDays && untilDays > 0 ? new Date(Date.now() - untilDays * 24 * 60 * 60 * 1000).toISOString() : undefined;
        return this.sendRequest('get_topics', { repo, since, until, author, num_topics: numTopics });
    }

    async getSentimentTimeline(repo: string, sinceDays?: number, untilDays?: number, author?: string, windowDays?: number): Promise<unknown> {
        const since = sinceDays ? new Date(Date.now() - sinceDays * 24 * 60 * 60 * 1000).toISOString() : undefined;
        const until = untilDays && untilDays > 0 ? new Date(Date.now() - untilDays * 24 * 60 * 60 * 1000).toISOString() : undefined;
        return this.sendRequest('get_sentiment_timeline', { repo, since, until, author, window_days: windowDays });
    }

    async getTopicDrift(repo: string, sinceDays?: number, untilDays?: number, author?: string, windowDays?: number, numTopics?: number): Promise<unknown> {
        const since = sinceDays ? new Date(Date.now() - sinceDays * 24 * 60 * 60 * 1000).toISOString() : undefined;
        const until = untilDays && untilDays > 0 ? new Date(Date.now() - untilDays * 24 * 60 * 60 * 1000).toISOString() : undefined;
        return this.sendRequest('get_topic_drift', { repo, since, until, author, window_days: windowDays, num_topics: numTopics });
    }

    async getKeywordTrends(repo: string, sinceDays?: number, untilDays?: number, author?: string, windowDays?: number, topN?: number): Promise<unknown> {
        const since = sinceDays ? new Date(Date.now() - sinceDays * 24 * 60 * 60 * 1000).toISOString() : undefined;
        const until = untilDays && untilDays > 0 ? new Date(Date.now() - untilDays * 24 * 60 * 60 * 1000).toISOString() : undefined;
        return this.sendRequest('get_keyword_trends', { repo, since, until, author, window_days: windowDays, top_n: topN });
    }

    // Productivity methods
    async getProductivityMetrics(repo: string, author?: string, sinceDays?: number, untilDays?: number, workHoursStart?: number, workHoursEnd?: number): Promise<unknown> {
        const since = sinceDays ? new Date(Date.now() - sinceDays * 24 * 60 * 60 * 1000).toISOString() : undefined;
        const until = untilDays && untilDays > 0 ? new Date(Date.now() - untilDays * 24 * 60 * 60 * 1000).toISOString() : undefined;
        return this.sendRequest('get_productivity_metrics', { repo, author, since, until, work_hours_start: workHoursStart, work_hours_end: workHoursEnd });
    }

    async getWorkRhythm(repo: string, author?: string, sinceDays?: number, untilDays?: number): Promise<unknown> {
        const since = sinceDays ? new Date(Date.now() - sinceDays * 24 * 60 * 60 * 1000).toISOString() : undefined;
        const until = untilDays && untilDays > 0 ? new Date(Date.now() - untilDays * 24 * 60 * 60 * 1000).toISOString() : undefined;
        return this.sendRequest('get_work_rhythm', { repo, author, since, until });
    }

    async getBurnoutRisk(repo: string, author?: string, sinceDays?: number, untilDays?: number): Promise<unknown> {
        const since = sinceDays ? new Date(Date.now() - sinceDays * 24 * 60 * 60 * 1000).toISOString() : undefined;
        const until = untilDays && untilDays > 0 ? new Date(Date.now() - untilDays * 24 * 60 * 60 * 1000).toISOString() : undefined;
        return this.sendRequest('get_burnout_risk', { repo, author, since, until });
    }

    async getActiveDays(repo: string, author?: string, sinceDays?: number, untilDays?: number): Promise<unknown> {
        const since = sinceDays ? new Date(Date.now() - sinceDays * 24 * 60 * 60 * 1000).toISOString() : undefined;
        const until = untilDays && untilDays > 0 ? new Date(Date.now() - untilDays * 24 * 60 * 60 * 1000).toISOString() : undefined;
        return this.sendRequest('get_active_days', { repo, author, since, until });
    }

    // AI Code Classification methods
    async classifyCodeBert(file: string, model?: string, codebertWeight?: number): Promise<unknown> {
        return this.sendRequest('predict_file', { file, model: model || 'ensemble', codebert_weight: codebertWeight || 0.7 });
    }

    // Dashboard methods
    async startDashboard(host: string = '0.0.0.0', port: number = 8080, corsOrigins?: string[], enableWebsocket: boolean = true, logLevel: string = 'info'): Promise<unknown> {
        return this.sendRequest('start_dashboard', { host, port, cors_origins: corsOrigins, enable_websocket: enableWebsocket, log_level: logLevel });
    }

    async stopDashboard(): Promise<unknown> {
        return this.sendRequest('stop_dashboard', {});
    }

    async getDashboardStatus(): Promise<unknown> {
        return this.sendRequest('get_dashboard_status', {});
    }

    // GitHub integration methods
    async authGithub(authType: string = 'pat', token?: string, tokenEnv: string = 'GITHUB_TOKEN'): Promise<unknown> {
        return this.sendRequest('auth_github', { auth_type: authType, token, token_env: tokenEnv });
    }

    async testGithubConnection(token?: string, tokenEnv: string = 'GITHUB_TOKEN'): Promise<unknown> {
        return this.sendRequest('test_github_connection', { token, token_env: tokenEnv });
    }

    async getGithubRateLimit(token?: string, tokenEnv: string = 'GITHUB_TOKEN'): Promise<unknown> {
        return this.sendRequest('get_github_rate_limit', { token, token_env: tokenEnv });
    }

    async listGithubRepos(owner?: string, perPage: number = 30, page: number = 1, token?: string, tokenEnv: string = 'GITHUB_TOKEN'): Promise<unknown> {
        return this.sendRequest('list_github_repos', { owner, per_page: perPage, page, token, token_env: tokenEnv });
    }

    async getGithubRepo(owner: string, name: string, token?: string, tokenEnv: string = 'GITHUB_TOKEN'): Promise<unknown> {
        return this.sendRequest('get_github_repo', { owner, name, token, token_env: tokenEnv });
    }

    async collectGithubRepo(owner: string, name: string, dataTypes: string[] = ['commits', 'prs', 'issues', 'reviews'], since?: string, until?: string, token?: string, tokenEnv: string = 'GITHUB_TOKEN'): Promise<unknown> {
        return this.sendRequest('collect_github_repo', { owner, name, data_types: dataTypes, since, until, token, token_env: tokenEnv });
    }

    disconnect() {
        this.connected = false;
        if (this.process) {
            this.process.kill();
            this.process = null;
        }
        this.pendingRequests.forEach(({ reject }) => {
            reject(new Error('Client disconnected'));
        });
        this.pendingRequests.clear();
    }

    isConnected(): boolean {
        return this.connected;
    }
}