import { createContext, use, useCallback, useMemo, useState, type ReactNode } from 'react';
import { Icon } from './Icon';

export type ToastTone = 'default' | 'warn' | 'fill';

export interface ToastInput {
  title: string;
  detail?: string;
  tone?: ToastTone;
}

interface ToastItem extends ToastInput {
  id: number;
}

interface ToastValue {
  push(toast: ToastInput): void;
}

const ToastContext = createContext<ToastValue | null>(null);

export function ToastProvider({ children }: { children: ReactNode }) {
  const [items, setItems] = useState<ToastItem[]>([]);

  const push = useCallback((toast: ToastInput) => {
    const id = Date.now() + Math.floor(Math.random() * 1000);
    setItems((prev) => [...prev.slice(-3), { ...toast, id }]);
    window.setTimeout(() => {
      setItems((prev) => prev.filter((item) => item.id !== id));
    }, 4500);
  }, []);

  const value = useMemo<ToastValue>(() => ({ push }), [push]);

  return (
    <ToastContext value={value}>
      {children}
      <div className="ps-toasts" role="region" aria-live="polite" aria-label="اعلان‌های سامانه">
        {items.map((item) => (
          <div
            key={item.id}
            className={['ps-toast', item.tone && item.tone !== 'default' ? `ps-toast--${item.tone}` : '']
              .filter(Boolean)
              .join(' ')}
          >
            <Icon name={item.tone === 'warn' ? 'alert' : 'info'} size="sm" />
            <div style={{ flex: 1, minWidth: 0 }}>
              <strong>{item.title}</strong>
              {item.detail ? <div style={{ opacity: 0.88 }}>{item.detail}</div> : null}
            </div>
          </div>
        ))}
      </div>
    </ToastContext>
  );
}

export function useToast(): ToastValue {
  const ctx = use(ToastContext);
  if (!ctx) throw new Error('useToast must be used inside <ToastProvider>');
  return ctx;
}
