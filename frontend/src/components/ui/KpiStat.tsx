import type { ReactNode } from 'react';

interface KpiStatProps {
  label: string;
  value: ReactNode;
  sub?: ReactNode;
  hot?: boolean;
  className?: string;
}

/** Compact KPI summary block with inset neutral surface or high-emphasis `--fill` mode. */
export function KpiStat({ label, value, sub, hot = false, className }: KpiStatProps) {
  return (
    <div className={['ps-kpi', hot ? 'ps-kpi--hot' : '', className ?? ''].filter(Boolean).join(' ')}>
      <span className="ps-kpi__label">{label}</span>
      <div className="ps-kpi__val">{value}</div>
      {sub ? <div className="ps-kpi__sub">{sub}</div> : null}
    </div>
  );
}
