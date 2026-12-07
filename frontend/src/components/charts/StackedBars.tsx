import { SvgChartFrame } from './SvgChartFrame';

export interface StackedDay {
  label: string;
  tier1: number;
  tier23: number;
  rocLos: number;
}

interface StackedBarsProps {
  days: StackedDay[];
  ariaLabel: string;
}

/** 7-day stacked event distribution bar chart matching the Alerts Center card. */
export function StackedBars({ days, ariaLabel }: StackedBarsProps) {
  const W = 380;
  const H = 165;
  const padX = 16;
  const padT = 16;
  const padB = 28;
  const plotH = H - padT - padB;
  const totals = days.map((d) => d.tier1 + d.tier23 + d.rocLos);
  const maxVal = Math.max(4, ...totals);
  const slotW = (W - padX * 2) / Math.max(1, days.length);
  const barW = Math.min(26, slotW * 0.56);

  return (
    <div className="ps-chart">
      <SvgChartFrame viewBoxWidth={W} viewBoxHeight={H} ariaLabel={ariaLabel}>
        <line x1={padX} y1={padT + plotH} x2={W - padX} y2={padT + plotH} stroke="var(--chart-grid)" strokeWidth="1" />
        {days.map((d, i) => {
          const cx = padX + slotW * i + slotW / 2;
          const x = cx - barW / 2;
          const h1 = (d.tier1 / maxVal) * plotH;
          const h2 = (d.tier23 / maxVal) * plotH;
          const h3 = (d.rocLos / maxVal) * plotH;
          const base = padT + plotH;
          return (
            <g key={d.label + i}>
              {h1 > 0 ? <rect x={x} y={base - h1} width={barW} height={h1} fill="var(--accent)" rx={3} /> : null}
              {h2 > 0 ? <rect x={x} y={base - h1 - h2} width={barW} height={h2} fill="var(--warn)" rx={3} /> : null}
              {h3 > 0 ? <rect x={x} y={base - h1 - h2 - h3} width={barW} height={h3} fill="var(--fill)" rx={3} /> : null}
              <text
                x={cx}
                y={H - 8}
                textAnchor="middle"
                fontSize="10"
                fill="var(--text-muted)"
                fontFamily="var(--font-body)"
              >
                {d.label}
              </text>
            </g>
          );
        })}
      </SvgChartFrame>
      <div className="ps-chart__legend">
        <span>
          <span className="ps-chart__swatch" style={{ background: 'var(--accent)' }} />
          سطح ۱
        </span>
        <span>
          <span className="ps-chart__swatch" style={{ background: 'var(--warn)' }} />
          سطح ۲ و ۳
        </span>
        <span>
          <span className="ps-chart__swatch" style={{ background: 'var(--fill)' }} />
          <bdi dir="ltr">Auto-RoC / LOS</bdi>
        </span>
      </div>
    </div>
  );
}
