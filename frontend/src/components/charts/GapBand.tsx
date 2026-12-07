import { useId } from 'react';

export interface BandRect {
  x: number;
  y: number;
  width: number;
  height: number;
}

interface GapBandProps {
  bands: BandRect[];
  tone?: 'hatch' | 'accent';
}

/** Diagonal hatched SVG overlay representing honest `OFFLINE` data gaps or `Auto-RoC` live bursts. */
export function GapBand({ bands, tone = 'hatch' }: GapBandProps) {
  const pid = useId().replace(/:/g, '');
  if (bands.length === 0) return null;

  const strokeColor = tone === 'accent' ? 'var(--accent-2)' : 'var(--chart-hatch)';

  return (
    <g aria-hidden="true">
      <defs>
        <pattern id={`gap-${pid}`} width="7" height="7" patternUnits="userSpaceOnUse" patternTransform="rotate(45)">
          <line x1="0" y1="0" x2="0" y2="7" stroke={strokeColor} strokeWidth="1.6" />
        </pattern>
      </defs>
      {bands.map((b, i) => (
        <rect
          key={i}
          x={b.x}
          y={b.y}
          width={Math.max(0, b.width)}
          height={Math.max(0, b.height)}
          fill={`url(#gap-${pid})`}
          rx={4}
        />
      ))}
    </g>
  );
}
