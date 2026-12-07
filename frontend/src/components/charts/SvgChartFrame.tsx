import type { ReactNode } from 'react';

interface SvgChartFrameProps {
  viewBoxWidth: number;
  viewBoxHeight: number;
  ariaLabel: string;
  inCard?: boolean;
  overlay?: ReactNode;
  children: ReactNode;
  className?: string;
}

/** Explicit LTR SVG frame with an HTML overlay layer so RTL and LTR labels never collide in SVG. */
export function SvgChartFrame({
  viewBoxWidth,
  viewBoxHeight,
  ariaLabel,
  inCard = false,
  overlay,
  children,
  className,
}: SvgChartFrameProps) {
  return (
    <div
      className={['ps-chart__frame', inCard ? 'ps-chart__frame--card' : '', className ?? ''].filter(Boolean).join(' ')}
      dir="ltr"
    >
      {overlay ? <div className="ps-chart__overlay">{overlay}</div> : null}
      <svg
        className="ps-chart__svg"
        viewBox={`0 0 ${viewBoxWidth} ${viewBoxHeight}`}
        preserveAspectRatio="xMidYMid meet"
        role="img"
        aria-label={ariaLabel}
      >
        {children}
      </svg>
    </div>
  );
}
