import React from 'react';

interface PageContainerProps {
  children: React.ReactNode;
  maxWidthClass?: string;
  className?: string;
}

export const PageContainer: React.FC<PageContainerProps> = ({
  children,
  maxWidthClass = 'max-w-[1620px]',
  className = '',
}) => (
  <div className={`min-h-full w-full px-3.5 py-4 sm:px-6 lg:px-7 lg:py-5 ${className}`}>
    <div className={`mx-auto w-full ${maxWidthClass} space-y-4`}>{children}</div>
  </div>
);

interface PageHeaderProps {
  title: React.ReactNode;
  subtitle?: React.ReactNode;
  icon?: React.ReactNode;
  eyebrow?: string;
  backAction?: React.ReactNode;
  actions?: React.ReactNode;
  children?: React.ReactNode;
  className?: string;
}

export const PageHeader: React.FC<PageHeaderProps> = ({
  title,
  subtitle,
  icon,
  eyebrow,
  backAction,
  actions,
  children,
  className = '',
}) => (
  <section className={`rg-glass-elevated rounded-2xl px-4 py-4 sm:px-6 sm:py-5 ${className}`}>
    <div className="flex flex-col gap-4 lg:flex-row lg:items-center lg:justify-between">
      <div className="flex min-w-0 items-start gap-3">
        {backAction}
        {icon && (
          <span className="mt-0.5 flex h-10 w-10 shrink-0 items-center justify-center rounded-xl border border-white/60 bg-gradient-to-br from-blue-500/15 via-sky-500/10 to-indigo-500/15 text-blue-600 shadow-xs dark:border-blue-400/20 dark:text-blue-300">
            {icon}
          </span>
        )}
        <div className="min-w-0">
          {eyebrow && (
            <p className="mb-1 text-[10px] font-bold uppercase tracking-[0.14em] text-blue-600 dark:text-sky-400">
              {eyebrow}
            </p>
          )}
          <h1 className="truncate text-lg font-bold tracking-tight text-slate-900 dark:text-white sm:text-xl lg:text-2xl">
            {title}
          </h1>
          {subtitle && (
            <p className="mt-1 text-xs leading-relaxed text-slate-600 dark:text-slate-300 sm:text-[13px]">
              {subtitle}
            </p>
          )}
        </div>
      </div>
      {actions && (
        <div className="flex shrink-0 flex-wrap items-center gap-2">
          {actions}
        </div>
      )}
    </div>
    {children && <div className="mt-4 border-t border-slate-200/70 pt-3.5 dark:border-slate-700/60">{children}</div>}
  </section>
);

interface GlassPanelProps extends React.HTMLAttributes<HTMLDivElement> {
  elevated?: boolean;
  subtle?: boolean;
  interactive?: boolean;
}

export const GlassPanel: React.FC<GlassPanelProps> = ({
  elevated = false,
  subtle = false,
  interactive = false,
  className = '',
  children,
  ...rest
}) => {
  const variant = elevated ? 'rg-glass-elevated' : subtle ? 'rg-glass-subtle' : 'rg-glass';
  return (
    <div
      className={`${variant} ${interactive ? 'rg-glass-interactive' : ''} rounded-2xl ${className}`}
      {...rest}
    >
      {children}
    </div>
  );
};

interface StatusPillProps {
  tone?: 'blue' | 'emerald' | 'amber' | 'violet' | 'rose' | 'slate';
  children: React.ReactNode;
  className?: string;
}

const TONE_MAP: Record<NonNullable<StatusPillProps['tone']>, string> = {
  blue: 'border-blue-200/80 bg-blue-50/85 text-blue-700 dark:border-blue-700/50 dark:bg-blue-950/60 dark:text-blue-300',
  emerald: 'border-emerald-200/80 bg-emerald-50/85 text-emerald-700 dark:border-emerald-700/50 dark:bg-emerald-950/60 dark:text-emerald-300',
  amber: 'border-amber-200/80 bg-amber-50/85 text-amber-800 dark:border-amber-700/50 dark:bg-amber-950/60 dark:text-amber-300',
  violet: 'border-violet-200/80 bg-violet-50/85 text-violet-700 dark:border-violet-700/50 dark:bg-violet-950/60 dark:text-violet-300',
  rose: 'border-rose-200/80 bg-rose-50/85 text-rose-700 dark:border-rose-700/50 dark:bg-rose-950/60 dark:text-rose-300',
  slate: 'border-slate-200/80 bg-slate-100/85 text-slate-700 dark:border-slate-700/50 dark:bg-slate-800/70 dark:text-slate-300',
};

export const StatusPill: React.FC<StatusPillProps> = ({ tone = 'slate', children, className = '' }) => (
  <span
    className={`inline-flex items-center gap-1.5 rounded-full border px-2.5 py-0.5 text-[11px] font-semibold backdrop-blur-xs ${TONE_MAP[tone]} ${className}`}
  >
    {children}
  </span>
);

interface EmptyStateProps {
  icon: React.ReactNode;
  title: string;
  description: string;
  actions?: React.ReactNode;
  className?: string;
}

export const EmptyState: React.FC<EmptyStateProps> = ({
  icon,
  title,
  description,
  actions,
  className = '',
}) => (
  <div className={`rg-glass-subtle flex flex-col items-center justify-center rounded-2xl px-6 py-10 text-center ${className}`}>
    <span className="mb-3 flex h-12 w-12 items-center justify-center rounded-2xl border border-white/70 bg-blue-50/90 text-blue-600 shadow-xs dark:border-blue-500/20 dark:bg-blue-950/60 dark:text-blue-300">
      {icon}
    </span>
    <h3 className="text-sm font-bold text-slate-900 dark:text-white">{title}</h3>
    <p className="mt-1 max-w-md text-xs leading-relaxed text-slate-600 dark:text-slate-300">{description}</p>
    {actions && <div className="mt-4 flex flex-wrap items-center justify-center gap-2">{actions}</div>}
  </div>
);

export const LoadingSkeleton: React.FC<{ rows?: number; className?: string }> = ({
  rows = 3,
  className = '',
}) => (
  <div className={`space-y-3 ${className}`} aria-busy="true" aria-label="Loading content">
    {Array.from({ length: rows }).map((_, i) => (
      <div
        key={i}
        className="rg-glass-subtle h-16 animate-pulse rounded-2xl bg-slate-200/45 dark:bg-slate-800/45"
      />
    ))}
  </div>
);
