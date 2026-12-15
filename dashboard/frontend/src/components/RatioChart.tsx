import { PieChart, Pie, Cell, ResponsiveContainer, Tooltip, Legend } from 'recharts';
import type { RatioResponse, FileRatioResponse } from '../types';

interface RatioChartProps {
  data: RatioResponse | FileRatioResponse;
  size?: number;
}

interface ChartDataEntry {
  name: string;
  value: number;
  color: string;
}

function CustomTooltip({ active, payload, chartData }: { active?: boolean; payload?: Array<{ name: string; value: number; color: string }>; chartData: ChartDataEntry[] }) {
  if (!active || !payload || !payload.length) return null;

  const entry = payload[0];
  const dataEntry = chartData.find(d => d.name === entry.name);
  const value = dataEntry?.value ?? 0;
  const total = chartData.reduce((s, d) => s + d.value, 0) || 1;

  return (
    <div className="bg-bg-primary border border-border-light rounded-md p-3 shadow-lg text-text-primary animate-fade-in">
      <div className="flex items-center gap-2">
        <div className="w-3 h-3 rounded-full" style={{ backgroundColor: entry.color }} />
        <span className="font-medium">{entry.name}</span>
      </div>
      <div className="mt-1 text-sm">
        {value} lines ({(value / total * 100).toFixed(1)}%)
      </div>
    </div>
  );
}

export function RatioChart({ data, size = 200 }: RatioChartProps) {
  const chartData: ChartDataEntry[] = [
    { name: 'Human', value: data.human, color: 'var(--color-success)' },
    { name: 'AI', value: data.ai, color: 'var(--color-primary)' },
    { name: 'Ambiguous', value: 'ambiguous' in data ? data.ambiguous : 0, color: 'var(--color-warning)' },
  ].filter(d => d.value > 0);

  if (chartData.length === 0) {
    return (
      <div className="flex items-center justify-center text-text-muted" style={{ width: size, height: size }}>
        No data
      </div>
    );
  }

  return (
    <div style={{ width: size, height: size }}>
      <ResponsiveContainer width="100%" height="100%">
        <PieChart>
          <Pie
            data={chartData}
            cx="50%"
            cy="50%"
            innerRadius={size * 0.35}
            outerRadius={size * 0.45}
            paddingAngle={2}
            dataKey="value"
            nameKey="name"
            label={({ name, percent }) => `${name} ${((percent ?? 0) * 100).toFixed(1)}%`}
            labelLine={false}
          >
            {chartData.map((entry, index) => (
              <Cell key={`cell-${index}`} fill={entry.color} />
            ))}
          </Pie>
          <Tooltip content={<CustomTooltip chartData={chartData} />} labelFormatter={(name) => name} />
          <Legend wrapperStyle={{ paddingTop: 16 }} />
        </PieChart>
      </ResponsiveContainer>
    </div>
  );
}