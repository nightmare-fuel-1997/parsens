import { clock, mmss } from '../../lib/format';
import { Button } from '../ui/Button';
import { Icon } from '../ui/Icon';
import { Ltr, Pill } from '../ui/primitives';

interface ConnectionBannerProps {
  variant: 'ws' | 'session';
  reconnectInSec?: number;
  lastUpdatedAt?: Date | string | number | null;
  onRetry?: () => void;
  onRelogin?: () => void;
}

/** Non-destructive connection lost banner (keeps stale readings dimmed) or session expired banner. */
export function ConnectionBanner({
  variant,
  reconnectInSec = 0,
  lastUpdatedAt,
  onRetry,
  onRelogin,
}: ConnectionBannerProps) {
  if (variant === 'session') {
    return (
      <section className="ps-conn ps-conn--session" role="alert">
        <div className="ps-conn__ico" aria-hidden="true">
          <Icon name="clock" size="lg" />
        </div>
        <div className="ps-conn__body">
          <h2 className="ps-conn__title">نشست شما منقضی شد</h2>
          <p className="ps-conn__sub">
            برای امنیت حساب، نشست پس از مدتی بسته می‌شود. پس از ورود دوباره به همین صفحه برمی‌گردید.
          </p>
        </div>
        {onRelogin ? (
          <div className="ps-conn__actions">
            <Button variant="on-fill" size="sm" onClick={onRelogin}>
              <Icon name="back" size="sm" />
              ورود دوباره
            </Button>
          </div>
        ) : null}
      </section>
    );
  }

  const timeStr = lastUpdatedAt ? clock.format(new Date(lastUpdatedAt)) : null;

  return (
    <section className="ps-conn ps-conn--ws" role="status">
      <div className="ps-conn__ico" aria-hidden="true">
        <Icon name="offline" size="lg" />
      </div>
      <div className="ps-conn__body">
        <h2 className="ps-conn__title">
          اتصال زنده قطع شد
          {reconnectInSec > 0 ? (
            <>
              {' '}
              · تلاش دوباره در <Ltr>{mmss(reconnectInSec)}</Ltr>
            </>
          ) : null}
        </h2>
        <p className="ps-conn__sub">
          {timeStr ? (
            <>
              مقادیر نمایش‌داده‌شده ممکن است از ساعت <Ltr>{timeStr}</Ltr> به‌روز نشده باشند. ثبت تله‌متری روی سرور ادامه
              دارد.
            </>
          ) : (
            'ثبت تله‌متری سنسورپک‌ها روی سرور ادامه دارد.'
          )}
        </p>
      </div>
      <div className="ps-conn__actions">
        <Pill tone="neutral">
          <Ltr>WebSocket</Ltr> · قطع
        </Pill>
        {onRetry ? (
          <Button variant="line" size="sm" onClick={onRetry}>
            <Icon name="refresh" size="sm" />
            اتصال دوباره
          </Button>
        ) : null}
      </div>
    </section>
  );
}
