import { useEffect, useRef } from 'react';
import type { StaffRole, SupportSessionMode } from '../../auth/types';
import { staffRoleLabel } from '../../auth/permissions';
import { clock, mmss } from '../../lib/format';
import { useCountdown } from '../../lib/useCountdown';
import { Icon } from '../ui/Icon';
import { Ltr, Pill } from '../ui/primitives';

export interface SessionBarProps {
  staffName: string;
  role: StaffRole;
  ticket: string;
  reason?: string;
  startedAt: Date | string | number;
  endsAt: Date | string | number;
  mode: SupportSessionMode;
  pendingOwnerApproval?: boolean;
  onModeChange?: (mode: SupportSessionMode) => void;
  onEnd: () => void;
}

/** Sticky top bar shown whenever platform staff enter a tenant org via `support_session`. */
export function SessionBar({
  staffName,
  role,
  ticket,
  reason,
  startedAt,
  endsAt,
  mode,
  pendingOwnerApproval = false,
  onModeChange,
  onEnd,
}: SessionBarProps) {
  const startMs = new Date(startedAt).getTime();
  const endMs = new Date(endsAt).getTime();
  const validRange = Number.isFinite(endMs) && endMs > 0;
  const remainingSec = useCountdown(validRange ? endMs : null);
  const endedRef = useRef(false);

  useEffect(() => {
    endedRef.current = false;
  }, [endMs]);

  useEffect(() => {
    if (!validRange || remainingSec > 0 || endedRef.current) return;
    endedRef.current = true;
    onEnd();
  }, [validRange, remainingSec, onEnd]);

  const totalSec = Math.max(1, Math.round((endMs - startMs) / 1000));
  const pct = Math.max(0, Math.min(100, Math.round((remainingSec / totalSec) * 100)));
  const endClock = validRange ? clock.format(endMs) : '—';
  const startClock = Number.isFinite(startMs) ? clock.format(startMs) : '—';

  return (
    <section className="ps-sess" role="region" aria-label="جلسهٔ پشتیبانی فعال">
      <div className="ps-sess__row">
        <div className="ps-sess__id">
          <span className="ps-sess__ico" aria-hidden="true">
            <Icon name="shield" size="sm" />
          </span>
          <span className="ps-sess__title">جلسهٔ پشتیبانی فعال</span>
          <Pill tone="warn-line">دسترسی ثبت‌شده</Pill>
        </div>

        <span className="ps-sess__sep" aria-hidden="true" />

        <div className="ps-sess__staff">
          <span>{staffName}</span>
          <Pill tone="on-warn">{staffRoleLabel(role)}</Pill>
        </div>

        <span className="ps-sess__sep" aria-hidden="true" />

        <div className="ps-sess__reason">
          <Icon name="ticket" size="sm" />
          <span className="ps-sess__reason-text">
            <strong>{ticket}</strong>
            {reason ? ` — ${reason}` : ''}
          </span>
        </div>

        <div className="ps-sess__timer">
          <span style={{ fontSize: 11.5, whiteSpace: 'nowrap' }}>زمان باقی‌مانده</span>
          <Ltr className="ps-sess__time">{mmss(remainingSec)}</Ltr>
          <span className="ps-sess__track" aria-hidden="true">
            <span className="ps-sess__fill" style={{ width: `${pct}%` }} />
          </span>
        </div>

        <button type="button" className="ps-sess__end" onClick={onEnd}>
          <Icon name="power" size="sm" />
          پایان جلسه
        </button>
      </div>

      <div className="ps-sess__sub">
        <div className="ps-sess__mode">
          <span style={{ fontWeight: 700 }}>سطح دسترسی:</span>
          <div className="ps-sess__seg" role="group" aria-label="سطح دسترسی جلسه">
            <button
              type="button"
              className={['ps-sess__seg-btn', mode === 'read_only' ? 'is-on' : ''].filter(Boolean).join(' ')}
              onClick={() => onModeChange?.('read_only')}
            >
              <Icon name="eye" size="sm" />
              فقط خواندنی
            </button>
            <button
              type="button"
              className={['ps-sess__seg-btn', mode === 'owner_approved' ? 'is-on' : ''].filter(Boolean).join(' ')}
              onClick={() => onModeChange?.('owner_approved')}
              disabled={!onModeChange && mode !== 'owner_approved'}
            >
              <Icon name="lock" size="sm" />
              با اجازهٔ مالک
              {pendingOwnerApproval ? ' (در انتظار)' : ''}
            </button>
          </div>
        </div>

        <div className="ps-sess__audit">
          <span>
            ذخیره در ثبت وقایع · شروع <Ltr>{startClock}</Ltr> · پایان خودکار <Ltr>{endClock}</Ltr>
          </span>
          <span className="visually-hidden" aria-live="polite">
            {remainingSec > 0 && remainingSec <= 120
              ? `کمتر از دو دقیقه تا پایان خودکار جلسه پشتیبانی باقی مانده است`
              : ''}
          </span>
        </div>
      </div>

      <div className="ps-sess__mtrack" aria-hidden="true">
        <span className="ps-sess__mfill" style={{ width: `${pct}%` }} />
      </div>
    </section>
  );
}
