import { useId } from 'react';
import { formatValue } from '../../lib/format';
import { Num } from '../ui/primitives';
import { GapBand, type BandRect } from './GapBand';
import { SvgChartFrame } from './SvgChartFrame';

export interface ChartPoint {
  label: string;
  /** `null` creates a genuine visual gap (never bridged across offline periods). */
  value: number | null;
}

export interface IndexRange {
  startIdx: number;
  endIdx: number;
  label?: string;
}

interface ThresholdChartProps {
  points: ChartPoint[];
  threshold?: { value: number; label: string };
  gapRanges?: IndexRange[];
  rocRanges?: IndexRange[];
  unit?: string;
  digits?: number;
  yMin?: number;
  yMax?: number;
  inCard?: boolean;
  ariaLabel: string;
}

/**
 * Environmental trend chart built strictly for telemetry honesty:
 * - Cuts the line & fill at every `null` point (no offline buffer -> never interpolate gaps).
 * - Renders `GapBand` hatched bars over `OFFLINE` windows with a single clear HTML label.
 * - Isolates threshold & gap labels into HTML overlay pills so RTL/LTR never collide inside SVG.
 */
export function ThresholdChart({
  points,
  threshold,
  gapRanges = [],
  rocRanges = [],
  unit = '°C',
  digits = 1,
  yMin: forcedMin,
  yMax: forcedMax,
  inCard = false,
  ariaLabel,
}: ThresholdChartProps) {
  const gradId = useId().replace(/:/g, '');
  const W = 620;
  const H = 190;
  const padL = 44;
  const padR = 14;
  const padT = 30;
  const padB = 26;
  const plotW = W - padL - padR;
  const plotH = H - padT - padB;

  const valid = points.map((p) => p.value).filter((v): v is number => v !== null && Number.isFinite(v));
  const candidates = [...valid, ...(threshold ? [threshold.value] : [])];
  const rawMin = candidates.length > 0 ? Math.min(...candidates) : 0;
  const rawMax = candidates.length > 0 ? Math.max(...candidates) : 30;
  const span = Math.max(2, rawMax - rawMin);
  const yMin = forcedMin ?? Math.floor(rawMin - span * 0.18);
  const yMax = forcedMax ?? Math.ceil(rawMax + span * 0.18);

  const count = Math.max(1, points.length - 1);
  const xAt = (idx: number) => padL + (idx / count) * plotW;
  const yAt = (val: number) => padT + ((yMax - val) / Math.max(0.001, yMax - yMin)) * plotH;

  // Split contiguous non-null runs into separate SVG paths so gaps stay open.
  const segments: { dLine: string; dArea: string; lastX: number; lastY: number }[] = [];
  let current: { x: number; y: number }[] = [];
  const flush = () => {
    if (current.length === 0) return;
    const dLine = current.map((pt, i) => `${i === 0 ? 'M' : 'L'} ${pt.x.toFixed(1)} ${pt.y.toFixed(1)}`).join(' ');
    const baseY = (padT + plotH).toFixed(1);
    const first = current[0];
    const last = current[current.length - 1];
    const dArea = `${dLine} L ${last.x.toFixed(1)} ${baseY} L ${first.x.toFixed(1)} ${baseY} Z`;
    segments.push({ dLine, dArea, lastX: last.x, lastY: last.y });
    current = [];
  };
  points.forEach((pt, idx) => {
    if (pt.value === null || !Number.isFinite(pt.value)) {
      flush();
    } else {
      current.push({ x: xAt(idx), y: yAt(pt.value) });
    }
  });
  flush();

  const toBand = (r: IndexRange): BandRect => {
    const s = Math.max(0, Math.min(points.length - 1, r.startIdx));
    const e = Math.max(s, Math.min(points.length - 1, r.endIdx));
    const x1 = xAt(s);
    const x2 = xAt(e);
    return { x: x1, y: padT, width: Math.max(8, x2 - x1), height: plotH };
  };

  const yTicks = [0, 0.33, 0.66, 1].map((t) => {
    const v = yMax - t * (yMax - yMin);
    return { y: padT + t * plotH, label: formatValue(v, 0) };
  });

  const xTickIdxs = points.length <= 1 ? [0] : [0, Math.floor((points.length - 1) * 0.33), Math.floor((points.length - 1) * 0.66), points.length - 1];
  const hasGap = gapRanges.length > 0 || points.some((p) => p.value === null);

  const overlay =
    threshold || hasGap ? (
      <>
        {threshold ? (
          <span className="ps-chart__pill">
            <span>{threshold.label}</span>
            <Num value={threshold.value} unit={unit} digits={digits} />
          </span>
        ) : (
          <span />
        )}
        {hasGap ? <span className="ps-chart__pill ps-chart__pill--warn">بدون داده — دستگاه بافر آفلاین ندارد</span> : null}
      </>
    ) : undefined;

  return (
    <div className="ps-chart">
      <SvgChartFrame viewBoxWidth={W} viewBoxHeight={H} ariaLabel={ariaLabel} inCard={inCard} overlay={overlay}>
        <defs>
          <linearGradient id={`area-${gradId}`} x1="0" y1="0" x2="0" y2="1">
            <stop offset="0%" stopColor="var(--accent)" stopOpacity="0.58" />
            <stop offset="100%" stopColor="var(--accent)" stopOpacity="0.04" />
          </linearGradient>
        </defs>

        {yTicks.map((tk, i) => (
          <g key={i}>
            <line x1={padL} y1={tk.y} x2={W - padR} y2={tk.y} stroke="var(--chart-grid)" strokeWidth="1" />
            <text
              x={padL - 8}
              y={tk.y + 4}
              textAnchor="end"
              fontSize="10.5"
              fill="var(--text-muted)"
              fontFamily="var(--font-body)"
            >
              {tk.label}
            </text>
          </g>
        ))}

        <GapBand bands={rocRanges.map(toBand)} tone="accent" />
        <GapBand bands={gapRanges.map(toBand)} tone="hatch" />

        {threshold ? (
          <line
            x1={padL}
            y1={yAt(threshold.value)}
            x2={W - padR}
            y2={yAt(threshold.value)}
            stroke="var(--text-strong)"
            strokeWidth="1.25"
            strokeDasharray="5 4"
          />
        ) : null}

        {segments.map((seg, i) => (
          <g key={i}>
            <path d={seg.dArea} fill={`url(#area-${gradId})`} />
            <path d={seg.dLine} fill="none" stroke="var(--text)" strokeWidth="2.4" strokeLinecap="round" strokeLinejoin="round" />
            {i === segments.length - 1 ? (
              <circle cx={seg.lastX} cy={seg.lastY} r="4.5" fill="var(--text-strong)" stroke="var(--surface-card)" strokeWidth="2" />
            ) : null}
          </g>
        ))}

        {xTickIdxs.map((idx, i) => (
          <text
            key={`${idx}-${i}`}
            x={xAt(idx)}
            y={H - 6}
            textAnchor={i === 0 ? 'start' : i === xTickIdxs.length - 1 ? 'end' : 'middle'}
            fontSize="10.5"
            fontWeight={i === xTickIdxs.length - 1 ? 700 : 500}
            fill={i === xTickIdxs.length - 1 ? 'var(--text-strong)' : 'var(--text-muted)'}
            fontFamily="var(--font-body)"
          >
            {points[idx]?.label ?? ''}
          </text>
        ))}
      </SvgChartFrame>
    </div>
  );
}
