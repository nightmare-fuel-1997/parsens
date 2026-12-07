import type { StaffRole, SupportSessionInfo } from '../../auth/types';
import { staffRoleLabel } from '../../auth/permissions';
import { clock, faNum } from '../../lib/format';
import { Icon, type IconName } from '../ui/Icon';
import { Card, Ltr, Pill } from '../ui/primitives';

interface SessionActivityItem {
  id: string;
  time: string;
  title: string;
  detail: string;
  icon: IconName;
  pendingBadge?: boolean;
}

export function SupportSessionPanel({
  session,
  staffName,
  staffRole,
}: {
  session: SupportSessionInfo;
  staffName: string;
  staffRole: StaffRole | null;
}) {
  const startMs = new Date(session.startedAt).getTime();
  const endMs = new Date(session.endsAt).getTime();
  const startClock = Number.isFinite(startMs) ? clock.format(startMs) : '۲۲:۵۴';
  const endClock = Number.isFinite(endMs) ? clock.format(endMs) : '۲۳:۲۴';

  const events: SessionActivityItem[] = [
    {
      id: 'se-1',
      time: startClock,
      title: 'شروع جلسهٔ پشتیبانی',
      detail: `تأیید TOTP · ${session.incidentId} · مدت ۳۰ دقیقه`,
      icon: 'shield',
    },
    {
      id: 'se-2',
      time: startClock,
      title: 'مشاهده داشبورد زنده',
      detail: `${session.orgName} · ${session.mode === 'read_only' ? 'فقط خواندنی' : 'با اجازهٔ مالک'}`,
      icon: 'eye',
    },
    {
      id: 'se-3',
      time: startClock,
      title: 'بررسی رخداد و تاریخچه هشدار',
      detail: session.reason || 'بازبینی تله‌متری و آستانه‌های فعال',
      icon: 'pulse',
    },
    {
      id: 'se-4',
      time: startClock,
      title:
        session.mode === 'owner_approved'
          ? 'مجوز تغییر عملیاتی فعال شد'
          : 'درخواست اجازه تغییر آستانه',
      detail:
        session.mode === 'owner_approved'
          ? 'تأیید‌شده توسط مالک سازمان در این جلسه'
          : 'ارسال به مالک سازمان جهت بررسی',
      icon: 'lock',
      pendingBadge: session.mode === 'read_only' && Boolean(session.pendingOwnerApproval),
    },
  ];

  return (
    <aside className="pf-sess-panel" aria-label="فعالیت و جزئیات جلسه پشتیبانی">
      <Card className="pf-card-grid">
        <div className="pf-head">
          <h2 className="ia-card-head__title">فعالیت این جلسه</h2>
          <Pill tone="neutral">{faNum(events.length)} رویداد</Pill>
        </div>

        <div>
          {events.map((ev) => (
            <div key={ev.id} className="pf-sess-ev">
              <span className="pf-sess-ev__ico" aria-hidden="true">
                <Icon name={ev.icon} size="sm" />
              </span>
              <div className="pf-sess-ev__body">
                <span className="pf-sess-ev__title">{ev.title}</span>
                {ev.pendingBadge ? (
                  <div>
                    <Pill tone="warn">در انتظار</Pill>
                  </div>
                ) : null}
                <span className="pf-sess-ev__sub">{ev.detail}</span>
              </div>
              <span className="ps-hint">
                <Ltr>{ev.time}</Ltr>
              </span>
            </div>
          ))}
        </div>
      </Card>

      <Card className="pf-card-grid">
        <h2 className="ia-card-head__title">جزئیات جلسه</h2>
        <div className="pf-kv">
          <span className="pf-kv__k">سازمان</span>
          <span className="pf-kv__v">{session.orgName}</span>
        </div>
        <div className="pf-kv">
          <span className="pf-kv__k">کارکنان</span>
          <span className="pf-kv__v">
            {staffName} · {staffRoleLabel(staffRole)}
          </span>
        </div>
        <div className="pf-kv">
          <span className="pf-kv__k">نقش پشتیبانی</span>
          <span className="pf-kv__v">{staffRoleLabel(staffRole)}</span>
        </div>
        <div className="pf-kv">
          <span className="pf-kv__k">بازه زمانی</span>
          <span className="pf-kv__v">
            <Ltr>
              {startClock} – {endClock}
            </Ltr>
          </span>
        </div>
        <div className="pf-kv">
          <span className="pf-kv__k">ثبت رخداد</span>
          <span className="pf-kv__v">ثبت وقایع سازمان</span>
        </div>
        <p className="ps-hint" style={{ margin: 0 }}>
          مالک سازمان این جلسه و همه‌ی اقدامات آن را در ثبت وقایع می‌بیند و می‌تواند جلسه را زودتر پایان دهد.
        </p>
      </Card>
    </aside>
  );
}
