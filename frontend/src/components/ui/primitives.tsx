import type { CSSProperties, ElementType, HTMLAttributes, ReactNode } from 'react';
import { formatValue } from '../../lib/format';

/* Card */
interface CardProps extends HTMLAttributes<HTMLElement> {
  as?: ElementType;
  className?: string;
  style?: CSSProperties;
  children?: ReactNode;
}
export function Card({ as: Tag = 'section', className, style, children, ...rest }: CardProps) {
  return (
    <Tag className={['ps-card', className ?? ''].filter(Boolean).join(' ')} style={style} {...rest}>
      {children}
    </Tag>
  );
}

/* Pill */
export type PillTone = 'neutral' | 'accent' | 'warn' | 'alert' | 'line' | 'warn-line' | 'ink' | 'on-warn';
export function Pill({
  tone = 'neutral',
  className,
  children,
}: {
  tone?: PillTone;
  className?: string;
  children: ReactNode;
}) {
  return <span className={['ps-pill', `ps-pill--${tone}`, className ?? ''].filter(Boolean).join(' ')}>{children}</span>;
}

/* Num — every number with a unit goes through here (isolated LTR; keeps the minus sign in place). */
interface NumProps {
  value: number | null | undefined;
  unit?: string;
  digits?: number;
  className?: string;
}
export function Num({ value, unit, digits = 1, className }: NumProps) {
  const text = value === null || value === undefined || Number.isNaN(value) ? '—' : formatValue(value, digits);
  return (
    <bdi dir="ltr" className={['num', className ?? ''].filter(Boolean).join(' ')}>
      {text}
      {unit && text !== '—' ? ` ${unit}` : ''}
    </bdi>
  );
}

/** LTR-isolated identifier or code (SP-260108, TIER 2, 23:05). */
export function Ltr({ children, className }: { children: ReactNode; className?: string }) {
  return (
    <bdi dir="ltr" className={['num', className ?? ''].filter(Boolean).join(' ')}>
      {children}
    </bdi>
  );
}

/* Skeleton */
interface SkeletonProps {
  width?: number | string;
  height?: number | string;
  radius?: number;
  className?: string;
}
export function Skeleton({ width = '100%', height = 14, radius, className }: SkeletonProps) {
  return (
    <div
      className={['ps-skel', className ?? ''].filter(Boolean).join(' ')}
      style={{ width, height, borderRadius: radius }}
      aria-hidden="true"
    />
  );
}

/* ErrorCard */
interface ErrorCardProps {
  code?: string;
  title: string;
  description?: ReactNode;
  actions?: ReactNode;
}
export function ErrorCard({ code, title, description, actions }: ErrorCardProps) {
  return (
    <Card className="ps-error" as="section">
      {code ? <div className="ps-error__code">{code}</div> : null}
      <h2>{title}</h2>
      {description ? <p className="ps-hint">{description}</p> : null}
      {actions ? <div className="ps-error__actions">{actions}</div> : null}
    </Card>
  );
}
