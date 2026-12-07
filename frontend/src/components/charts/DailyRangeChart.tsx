import { faNum, formatValue } from '../../lib/format';
import { Num } from '../ui/primitives';
import { SvgChartFrame } from './SvgChartFrame';

export interface DailyRangePoint {
  label: string;
  min: number | null;
  avg: number | null;
  max: number | null;
  alerts?: number;
}

interface DailyRangeChartProps {
  days: DailyRangePoint[];
  threshold?: { value: number; label: string };
  unit?: string;
  ariaLabel: string;
}

/** Daily min-max range bar + average polyline chart for the Reports & Jalali Export view. */
export function DailyRangeChart({ days, threshold, unit = '°C', ariaLabel }: DailyRangeChartProps) {
  const W = 640;
  const H = 210;
  const padL = 44;
  const padR = 16;
  const padT = 30;
  const padB = 34;
  const plotW = W - padL - padR;
  const plotH = H - padT - padB;

  const vals: number[] = [];
  days.forEach((d) => {
    if (d.min !== null) vals.push(d.min);
    if (d.avg !== null) vals.push(d.avg);
    if (d.max !== null) vals.push(d.max);
  });
  if (threshold) vals.push(threshold.value);

  const rawMin = vals.length ? Math.min(...vals) : 0;
  const rawMax = vals.length ? Math.max(...vals) : 30;
  const span = Math.max(2, rawMax - rawMin);
  const yMin = Math.floor(rawMin - span * 0.16);
  const yMax = Math.ceil(rawMax + span * 0.16);
  const yAt = (v: number) => padT + ((yMax - v) / Math.max(0.001, yMax - yMin)) * plotH;

  const slotW = plotW / Math.max(1, days.length);
  const barW = Math.min(22, slotW * 0.42);
  const cxAt = (i: number) => padL + slotW * i + slotW / 2;

  const avgRuns: string[] = [];
  let run: string[] = [];
  days.forEach((d, i) => {
    if (d.avg === null) {
      if (run.length) avgRuns.push(run.join(' '));
      run = [];
    } else {
      run.push(`${run.length === 0 ? 'M' : 'L'}${cxAt(i).toFixed(1)},${yAt(d.avg).toFixed(1)}`);
    }
  });
  if (run.length) avgRuns.push(run.join(' '));

  const overlay = threshold ? (
    <span className="ps-chart__pill">
      <span>{threshold.label}</span>
      <Num value={threshold.value} unit={unit} />
    </span>
  ) : undefined;

  return (
    <div className="ps-chart">
      <SvgChartFrame viewBoxWidth={W} viewBoxHeight={H} ariaLabel={ariaLabel} overlay={overlay}>
        {[0, 0.5, 1].map((t, i) => {
          const y = padT + t * plotH;
          const v = yMax - t * (yMax - yMin);
          return (
            <g key={i}>
              <line x1={padL} y1={y} x2={W - padR} y2={y} stroke="var(--chart-grid)" strokeWidth="1" />
              <text x={padL - 8} y={y + 4} textAnchor="end" fontSize="10.5" fill="var(--text-muted)">
                {formatValue(v, 0)}
              </text>
            </g>
          );
        })}

        {threshold ? (
          <line
            x1={padL}
            y1={yAt(threshold.value)}
            x2={W - padR}
            y2={yAt(threshold.value)}
            stroke="var(--text-strong)"
            strokeWidth="1.2"
            strokeDasharray="5 4"
          />
        ) : null}

        {days.map((d, i) => {
          const cx = cxAt(i);
          if (d.min === null || d.max === null) return null;
          const top = yAt(d.max);
          const bot = yAt(d.min);
          return (
            <g key={d.label + i}>
              <rect
                x={cx - barW / 2}
                y={top}
                width={barW}
                height={Math.max(4, bot - top)}
                rx={4}
                fill="var(--accent)"
                fillOpacity="0.65"
              />
              {d.alerts && d.alerts > 0 ? (
                <text x={cx} y={Math.max(14, top - 5)} textAnchor="middle" fontSize="9.5" fontWeight="700" fill="var(--text-strong)">
                  {faNum(d.alerts)}
                </text>
              ) : null}
              <text x={cx} y={H - 10} textAnchor="middle" fontSize="10" fill="var(--text-muted)">
                {d.label}
              </text>
            </g>
          );
        })}

        {avgRuns.map((d, i) => (
          <path key={i} d={d} fill="none" stroke="var(--text)" strokeWidth="2.4" strokeLinecap="round" strokeLinejoin="round" />
        ))}
      </SvgChartFrame>
      <div className="ps-chart__legend">
        <span>
          <span className="ps-chart__swatch" style={{ background: 'var(--accent)' }} />
          بازه‌ی کمینه تا بیشینه
        </span>
        <span>
          <span className="ps-chart__swatch" style={{ background: 'var(--text)' }} />
          میانگین روزانه
        </span>
      </div>
    </div>
  );
}
