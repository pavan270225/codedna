import { forwardRef } from 'react';

interface StatCardProps {
  title: string;
  value: string | number;
  icon: React.ReactNode;
  color: string;
  subtitle?: string;
}

export const StatCard = forwardRef<HTMLDivElement, StatCardProps>(
  ({ title, value, icon, color, subtitle }, ref) => (
    <div
      ref={ref}
      className="card animate-fade-in"
    >
      <div className="flex items-center gap-3">
        <div
          className="flex items-center justify-center rounded-md"
          style={{
            backgroundColor: `${color}20`,
            color,
            padding: '8px',
          }}
        >
          {icon}
        </div>
        <span className="text-text-muted text-sm">{title}</span>
      </div>
      <div className="text-3xl font-semibold text-text-primary">
        {value}
      </div>
      {subtitle && (
        <div className="text-text-muted text-xs">{subtitle}</div>
      )}
    </div>
  )
);

StatCard.displayName = 'StatCard';