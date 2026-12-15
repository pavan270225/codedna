import { useEffect, useState } from 'react';
import { Brain, User, HelpCircle, FileText, RefreshCw } from 'lucide-react';
import { RatioChart } from './components/RatioChart';
import { StatCard } from './components/StatCard';
import { api } from './api';
import type { DashboardSummary, RatioResponse, AttributionResponse, FileRatioResponse } from './types';

function App() {
  const [summary, setSummary] = useState<DashboardSummary | null>(null);
  const [globalRatio, setGlobalRatio] = useState<RatioResponse | null>(null);
  const [fileRatios, setFileRatios] = useState<FileRatioResponse[]>([]);
  const [attributions, setAttributions] = useState<AttributionResponse[]>([]);
  const [selectedFile, setSelectedFile] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  async function loadData() {
    try {
      setLoading(true);
      setError(null);
      const [summaryData, ratioData, filesData] = await Promise.all([
        api.summary(),
        api.globalRatio(),
        api.files(),
      ]);
      setSummary(summaryData);
      setGlobalRatio(ratioData);

      const fileRatiosData = await Promise.all(
        filesData.map(f => api.fileRatio(f))
      );
      setFileRatios(fileRatiosData);

      if (filesData.length > 0) {
        const attrs = await api.attributions({ limit: 50 });
        setAttributions(attrs);
      }
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Failed to load data');
    } finally {
      setLoading(false);
    }
  }

  const handleRefresh = () => {
    loadData();
  };

  const handleFileSelect = async (file: string) => {
    setSelectedFile(file);
    try {
      const attrs = await api.attributions({ file, limit: 100 });
      setAttributions(attrs);
    } catch (e) {
      console.error('Failed to load attributions:', e);
    }
  };

  const getLabelColor = (label: string) => {
    switch (label.toLowerCase()) {
      case 'human': return 'success';
      case 'ai-generated': return 'primary';
      case 'ai-modified': return 'warning';
      case 'ambiguous': return 'neutral';
      default: return 'neutral';
    }
  };

  useEffect(() => {
    loadData();
  }, []);

  if (loading) {
    return (
      <div className="min-h-screen flex items-center justify-center animate-fade-in">
        <div className="text-text-muted text-lg">Loading CodeDNA Dashboard...</div>
      </div>
    );
  }

  if (error) {
    return (
      <div className="min-h-screen flex items-center justify-center p-4 animate-fade-in">
        <div className="text-center text-error">
          <h2 className="text-2xl font-semibold mb-2">Error loading dashboard</h2>
          <p className="mb-4 text-text-secondary">{error}</p>
          <button onClick={handleRefresh} className="btn btn-primary">
            <RefreshCw className="w-4 h-4" />
            Retry
          </button>
        </div>
      </div>
    );
  }

  return (
    <div className="min-h-screen bg-bg-secondary text-text-primary">
      <header className="border-b border-border-light bg-bg-primary sticky top-0 z-10">
        <div className="container py-4">
          <div className="flex items-center justify-between">
            <div className="flex items-center gap-3">
              <Brain className="w-8 h-8 text-primary" />
              <h1 className="text-2xl font-bold text-text-primary">CodeDNA Dashboard</h1>
            </div>
            <button onClick={handleRefresh} disabled={loading} className="btn btn-primary">
              <RefreshCw className="w-4 h-4" />
              Refresh
            </button>
          </div>
        </div>
      </header>

      <main className="container py-6">
        <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4 mb-6 animate-fade-in">
          <StatCard
            title="Human Lines"
            value={summary?.human_lines.toLocaleString() ?? 0}
            icon={<User size={20} />}
            color="#22c55e"
            subtitle={`${summary?.human_pct?.toFixed(1) ?? 0}%`}
          />
          <StatCard
            title="AI Lines"
            value={summary?.ai_lines.toLocaleString() ?? 0}
            icon={<Brain size={20} />}
            color="#3b82f6"
          />
          <StatCard
            title="Ambiguous"
            value={summary?.ambiguous_lines.toLocaleString() ?? 0}
            icon={<HelpCircle size={20} />}
            color="#a855f7"
          />
          <StatCard
            title="Files Tracked"
            value={summary?.total_files ?? 0}
            icon={<FileText size={20} />}
            color="#eab308"
          />
        </div>

        <div className="grid grid-cols-1 lg:grid-cols-3 gap-6 mb-6 animate-slide-up">
          <div className="lg:col-span-1">
            <h2 className="text-lg font-semibold text-text-primary mb-4">Global H/AI Ratio</h2>
            <div className="card">
              <div className="card-content flex flex-col items-center gap-4 min-h-[300px] justify-center">
                <RatioChart data={globalRatio ?? { human: 0, ai: 0, total: 0, human_pct: 0 }} size={240} />
                <div className="text-center text-text-muted">
                  <p className="text-base">
                    {globalRatio?.human_pct?.toFixed(1) ?? 0}% human-written
                  </p>
                </div>
              </div>
            </div>
          </div>

          <div className="lg:col-span-2">
            <div className="flex justify-between items-center mb-4">
              <h2 className="text-lg font-semibold text-text-primary">File Breakdown</h2>
              <span className="text-xs text-text-muted">
                {fileRatios.length} files tracked
              </span>
            </div>
            <div className="card overflow-hidden">
              <div className="overflow-x-auto">
                <table className="w-full border-collapse text-sm">
                  <thead>
                    <tr className="bg-bg-tertiary">
                      <th className="px-4 py-3 text-left border-b border-border-light">File</th>
                      <th className="px-4 py-3 text-right border-b border-border-light">Human</th>
                      <th className="px-4 py-3 text-right border-b border-border-light">AI</th>
                      <th className="px-4 py-3 text-right border-b border-border-light">Amb.</th>
                      <th className="px-4 py-3 text-right border-b border-border-light">Human %</th>
                    </tr>
                  </thead>
                  <tbody>
                    {fileRatios.map((fr, i) => (
                      <tr
                        key={fr.file}
                        className={`cursor-pointer transition-colors ${
                          selectedFile === fr.file ? 'bg-primary-light' :
                          i % 2 === 0 ? '' : 'bg-bg-tertiary/50'
                        } hover:bg-bg-tertiary`}
                        onClick={() => handleFileSelect(fr.file)}
                      >
                        <td className="px-4 py-2.5 border-b border-border-light font-mono text-xs">
                          {fr.file.split('/').pop() || fr.file}
                        </td>
                        <td className="px-4 py-2.5 text-right border-b border-border-light text-success font-medium">
                          {fr.human}
                        </td>
                        <td className="px-4 py-2.5 text-right border-b border-border-light text-primary font-medium">
                          {fr.ai}
                        </td>
                        <td className="px-4 py-2.5 text-right border-b border-border-light text-warning font-medium">
                          {fr.ambiguous}
                        </td>
                        <td className="px-4 py-2.5 text-right border-b border-border-light font-semibold">
                          {fr.human_pct.toFixed(1)}%
                        </td>
                      </tr>
                    ))}
                    {fileRatios.length === 0 && (
                      <tr>
                        <td colSpan={5} className="px-4 py-10 text-center text-text-muted">
                          No attribution data yet. Open files in VS Code with CodeDNA extension.
                        </td>
                      </tr>
                    )}
                  </tbody>
                </table>
              </div>
            </div>
          </div>
        </div>

        {selectedFile && (
          <div className="animate-slide-up">
            <h2 className="text-lg font-semibold text-text-primary mb-4">
              Attributions for <span className="font-mono text-text-secondary">{selectedFile}</span>
            </h2>
            <div className="card overflow-hidden">
              <div className="overflow-x-auto">
                <table className="w-full border-collapse text-sm">
                  <thead>
                    <tr className="bg-bg-tertiary">
                      <th className="px-4 py-2.5 text-left border-b border-border-light">Lines</th>
                      <th className="px-4 py-2.5 text-left border-b border-border-light">Label</th>
                      <th className="px-4 py-2.5 text-right border-b border-border-light">Confidence</th>
                      <th className="px-4 py-2.5 text-left border-b border-border-light">Source</th>
                    </tr>
                  </thead>
                  <tbody>
                    {attributions.map((a, i) => (
                      <tr key={`${a.file}-${a.start_line}-${a.end_line}`} className={i % 2 === 0 ? '' : 'bg-bg-tertiary/50'}>
                        <td className="px-4 py-2 border-b border-border-light font-mono text-xs">
                          {a.start_line}–{a.end_line}
                        </td>
                        <td className="px-4 py-2 border-b border-border-light">
                          <span className={`badge badge-${getLabelColor(a.label)}`}>
                            {a.label}
                          </span>
                        </td>
                        <td className="px-4 py-2 text-right border-b border-border-light font-medium">
                          {(a.confidence * 100).toFixed(0)}%
                        </td>
                        <td className="px-4 py-2 border-b border-border-light text-text-muted text-xs">
                          {a.source_hint || '—'}
                        </td>
                      </tr>
                    ))}
                    {attributions.length === 0 && (
                      <tr>
                        <td colSpan={4} className="px-4 py-10 text-center text-text-muted">
                          No attributions for this file
                        </td>
                      </tr>
                    )}
                  </tbody>
                </table>
              </div>
            </div>
          </div>
        )}
      </main>
    </div>
  );
}

export default App;