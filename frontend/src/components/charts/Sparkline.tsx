interface SparklineProps {
  values: (number | null)[];
  width?: number;
  height?: number;
  ariaLabel?: string;
}

/** Compact 96x28 inline trend line that preserves null gaps instead of bridging them. */
export function Sparkline({ values, width = 96, height = 28, ariaLabel }: SparklineProps) {
  const nums = values.filter((v): v is number => v !== null && Number.isFinite(v));
  const min = nums.length ? Math.min(...nums) : 0;
  const max = nums.length ? Math.max(...nums) : 1;
  const span = Math.max(0.5, max - min);
  const pad = 3;
  const count = Math.max(1, values.length - 1);

  const runs: string[] = [];
  let pts: string[] = [];
  values.forEach((v, i) => {
    if (v === null || !Number.isFinite(v)) {
      if (pts.length > 1) runs.push(pts.join(' '));
      pts = [];
      return;
    }
    const x = pad + (i / count) * (width - pad * 2);
    const y = pad + ((max - v) / span) * (height - pad * 2);
    pts.push(`${pts.length === 0 ? 'M' : 'L'}${x.toFixed(1)},${y.toFixed(1)}`);
  });
  if (pts.length > 0) runs.push(pts.join(' '));

  return (
    <svg
      width={width}
      height={height}
      viewBox={`0 0 ${width} ${height}`}
      className="ps-spark"
      role={ariaLabel ? 'img' : undefined}
      aria-label={ariaLabel}
      aria-hidden={ariaLabel ? undefined : true}
      style={{ direction: 'ltr' }}
    >
      {runs.map((d, i) => (
        <path key={i} d={d} fill="none" stroke="var(--accent-2)" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" />
      ))}
    </svg>
  );
}
