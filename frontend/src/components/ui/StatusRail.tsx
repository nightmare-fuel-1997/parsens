export type RailTone = 'fill' | 'accent' | 'accent2' | 'warn' | 'ink' | 'muted' | 'dashed';

export interface RailSegment {
  tone: RailTone;
  count: number;
  label?: string;
}

interface StatusRailProps {
  segments: RailSegment[];
  ariaLabel?: string;
  className?: string;
}

/** Segmented horizontal status rail for facility groups and fleet summaries. */
export function StatusRail({ segments, ariaLabel, className }: StatusRailProps) {
  const total = segments.reduce((sum, s) => sum + Math.max(0, s.count), 0);
  if (total === 0) {
    return (
      <div className={['ps-rail', className ?? ''].filter(Boolean).join(' ')} aria-label={ariaLabel}>
        <span className="ps-rail__seg ps-rail__seg--muted" style={{ flexGrow: 1 }} />
      </div>
    );
  }
  return (
    <div className={['ps-rail', className ?? ''].filter(Boolean).join(' ')} role="img" aria-label={ariaLabel}>
      {segments
        .filter((s) => s.count > 0)
        .map((s, idx) => (
          <span
            key={`${s.tone}-${idx}`}
            className={`ps-rail__seg ps-rail__seg--${s.tone}`}
            style={{ flexGrow: s.count }}
            title={s.label}
          />
        ))}
    </div>
  );
}

/** 4px vertical status rail aligned along the start edge of a slot row/card. */
export function SlotEdgeRail({ tone }: { tone: RailTone }) {
  return <span className={`ps-edge-rail ps-edge-rail--${tone}`} aria-hidden="true" />;
}
