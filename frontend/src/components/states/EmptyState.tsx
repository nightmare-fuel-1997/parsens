import type { ReactNode } from 'react';
import { Button } from '../ui/Button';
import { Icon } from '../ui/Icon';

interface EmptyAction {
  label: string;
  onClick: () => void;
}

interface EmptyStateProps {
  illustration?: ReactNode;
  title: string;
  description?: string;
  primary?: EmptyAction;
  secondary?: EmptyAction;
  size?: 'page' | 'widget';
  className?: string;
}

/** Empty state for whole pages (illustration + actions) and inline widgets (compact, no button). */
export function EmptyState({
  illustration,
  title,
  description,
  primary,
  secondary,
  size = 'page',
  className,
}: EmptyStateProps) {
  if (size === 'widget') {
    return (
      <div className={['ps-empty--widget', className ?? ''].filter(Boolean).join(' ')}>
        {illustration ?? <Icon name="info" size="sm" />}
        <span>{title}</span>
      </div>
    );
  }

  return (
    <section className={['ps-empty--page', className ?? ''].filter(Boolean).join(' ')}>
      <div className="ps-empty__art" aria-hidden="true">
        {illustration ?? <Icon name="chip" size="lg" />}
      </div>
      <h2>{title}</h2>
      {description ? <p className="ps-hint" style={{ maxWidth: 460 }}>{description}</p> : null}
      {primary || secondary ? (
        <div className="ps-empty__actions">
          {primary ? <Button onClick={primary.onClick}>{primary.label}</Button> : null}
          {secondary ? (
            <Button variant="line" onClick={secondary.onClick}>
              {secondary.label}
            </Button>
          ) : null}
        </div>
      ) : null}
    </section>
  );
}
