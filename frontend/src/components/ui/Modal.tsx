import { useEffect, useId, type ReactNode } from 'react';
import { Button } from './Button';
import { Icon } from './Icon';

interface ModalProps {
  open: boolean;
  onClose: () => void;
  title: string;
  subtitle?: string;
  footer?: ReactNode;
  size?: 'sm' | 'md' | 'lg';
  sheetOnMobile?: boolean;
  children: ReactNode;
}

/** Accessible dialog that collapses cleanly into a mobile bottom sheet below 768px. */
export function Modal({
  open,
  onClose,
  title,
  subtitle,
  footer,
  size = 'md',
  sheetOnMobile = true,
  children,
}: ModalProps) {
  const titleId = useId();

  useEffect(() => {
    if (!open) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') onClose();
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [open, onClose]);

  if (!open) return null;

  return (
    <div
      className={['ps-backdrop', sheetOnMobile ? 'ps-backdrop--sheet' : ''].filter(Boolean).join(' ')}
      onClick={(e) => {
        if (e.target === e.currentTarget) onClose();
      }}
    >
      <section
        className={['ps-modal', size !== 'md' ? `ps-modal--${size}` : ''].filter(Boolean).join(' ')}
        role="dialog"
        aria-modal="true"
        aria-labelledby={titleId}
      >
        <div className="ps-modal__handle" aria-hidden="true" />
        <header className="ps-modal__head">
          <div>
            <h2 id={titleId} className="ps-modal__title">
              {title}
            </h2>
            {subtitle ? <p className="ps-hint">{subtitle}</p> : null}
          </div>
          <Button variant="ghost" size="icon" onClick={onClose} aria-label="بستن">
            <Icon name="close" />
          </Button>
        </header>
        <div className="ps-modal__body">{children}</div>
        {footer ? <footer className="ps-modal__foot">{footer}</footer> : null}
      </section>
    </div>
  );
}
