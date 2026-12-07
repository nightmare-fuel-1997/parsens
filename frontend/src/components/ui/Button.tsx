import type { ButtonHTMLAttributes, ReactNode } from 'react';
import { Icon } from './Icon';

interface ButtonProps extends ButtonHTMLAttributes<HTMLButtonElement> {
  variant?: 'primary' | 'ghost' | 'line' | 'on-fill';
  size?: 'md' | 'sm' | 'icon';
  block?: boolean;
  loading?: boolean;
  locked?: boolean;
  children?: ReactNode;
}

export function Button({
  variant = 'primary',
  size = 'md',
  block = false,
  loading = false,
  locked = false,
  className,
  disabled,
  type = 'button',
  children,
  ...rest
}: ButtonProps) {
  const cls = [
    'ps-btn',
    locked ? 'ps-btn--locked' : `ps-btn--${variant}`,
    size !== 'md' ? `ps-btn--${size}` : '',
    block ? 'ps-btn--block' : '',
    className ?? '',
  ]
    .filter(Boolean)
    .join(' ');
  return (
    <button
      type={type}
      className={cls}
      disabled={disabled || loading || locked}
      aria-busy={loading || undefined}
      {...rest}
    >
      <span className="ps-btn__lead" aria-hidden="true" translate="no">
        {loading ? <span className="ps-spinner" /> : locked ? <Icon name="lock" size="sm" /> : null}
      </span>
      <span className="ps-btn__label">{children}</span>
    </button>
  );
}
