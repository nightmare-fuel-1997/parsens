import { useState, type FormEvent } from 'react';
import type {
  AlertSubscription,
  MaintenanceMute,
  SensorGroup,
  SensorSlot,
  ThresholdProfile,
} from '../../api/types';
import { Button } from '../ui/Button';
import { Icon } from '../ui/Icon';
import { Modal } from '../ui/Modal';
import { Ltr } from '../ui/primitives';
import { useToast } from '../ui/Toast';
import { api } from '../../lib/api';
import { errorMessage } from '../../lib/errors';
import { faNum } from '../../lib/format';

const MUTE_HOURS = [1, 2, 4, 24] as const;

export function MuteCreateModal({
  open,
  onClose,
  slots,
  groups,
  onCreated,
}: {
  open: boolean;
  onClose: () => void;
  slots: SensorSlot[];
  groups: SensorGroup[];
  onCreated: (m: MaintenanceMute) => void;
}) {
  const { push } = useToast();
  const [target, setTarget] = useState<string>(slots[0] ? `slot:${slots[0].id}` : '');
  const [hours, setHours] = useState<number>(2);
  const [reason, setReason] = useState('سرویس و نگهداری دوره‌ای تجهیزات');
  const [busy, setBusy] = useState(false);

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    setBusy(true);
    try {
      const effectiveTarget =
        target || (slots[0] ? `slot:${slots[0].id}` : groups[0] ? `group:${groups[0].id}` : '');
      const [kind, id] = effectiveTarget.split(':');
      const now = Date.now();
      const created = await api<MaintenanceMute>('/mutes/', {
        method: 'POST',
        body: {
          slot_id: kind === 'slot' ? id : null,
          group_id: kind === 'group' ? id : null,
          starts_at: new Date(now).toISOString(),
          ends_at: new Date(now + hours * 3600_000).toISOString(),
          reason: reason.trim() || 'نگهداری دوره‌ای',
        },
      });
      onCreated(created);
      push({ title: 'پنجره سکوت ثبت شد', detail: `به مدت ${faNum(hours)} ساعت فعال شد.`, tone: 'fill' });
      onClose();
    } catch (err) {
      push({ title: 'خطا در ثبت سکوت', detail: errorMessage(err), tone: 'warn' });
    } finally {
      setBusy(false);
    }
  };

  return (
    <Modal open={open} onClose={onClose} title="ثبت پنجره سکوت نگهداری" subtitle="عدم ارسال هشدار هنگام تعمیرات" size="md">
      <form className="stack" onSubmit={submit}>
        <label className="ps-field">
          <span className="ps-field__label">محدوده هدف (جایگاه یا گروه)</span>
          <select className="ps-input" value={target || (slots[0] ? `slot:${slots[0].id}` : '')} onChange={(e) => setTarget(e.target.value)}>
            <optgroup label="جایگاه‌ها">
              {slots.map((s) => (
                <option key={s.id} value={`slot:${s.id}`}>
                  {s.name} ({s.code})
                </option>
              ))}
            </optgroup>
            <optgroup label="گروه‌ها">
              {groups.map((g) => (
                <option key={g.id} value={`group:${g.id}`}>
                  گروه: {g.name}
                </option>
              ))}
            </optgroup>
          </select>
        </label>

        <div className="ps-field">
          <span className="ps-field__label">مدت زمان سکوت</span>
          <div className="al-chips-pick">
            {MUTE_HOURS.map((h) => (
              <Button
                key={h}
                size="sm"
                variant={hours === h ? 'primary' : 'line'}
                onClick={() => setHours(h)}
              >
                {faNum(h)} ساعت
              </Button>
            ))}
          </div>
        </div>

        <label className="ps-field">
          <span className="ps-field__label">دلیل نگهداری</span>
          <input className="ps-input" value={reason} onChange={(e) => setReason(e.target.value)} required />
        </label>

        <div className="row" style={{ justifyContent: 'flex-end' }}>
          <Button variant="ghost" onClick={onClose}>انصراف</Button>
          <Button type="submit" loading={busy}>ثبت سکوت موقت</Button>
        </div>
      </form>
    </Modal>
  );
}

export function ApplyProfileModal({
  open,
  onClose,
  profiles,
  slots,
}: {
  open: boolean;
  onClose: () => void;
  profiles: ThresholdProfile[];
  slots: SensorSlot[];
}) {
  const { push } = useToast();
  const [profileId, setProfileId] = useState(profiles[0]?.id ?? '');
  const [slotId, setSlotId] = useState(slots[0]?.id ?? '');
  const [busy, setBusy] = useState(false);

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    const pid = profileId || profiles[0]?.id;
    const sid = slotId || slots[0]?.id;
    if (!pid || !sid) return;
    setBusy(true);
    try {
      await api(`/slots/${sid}/threshold-profile/`, {
        method: 'PUT',
        body: { profile_id: pid },
      });
      const profName = profiles.find((p) => p.id === pid)?.name ?? '';
      const slotName = slots.find((s) => s.id === sid)?.name ?? '';
      push({ title: 'پروفیل اعمال شد', detail: `پروفیل «${profName}» روی «${slotName}» ثبت شد.`, tone: 'fill' });
      onClose();
    } catch (err) {
      push({ title: 'خطا در اعمال پروفیل', detail: errorMessage(err), tone: 'warn' });
    } finally {
      setBusy(false);
    }
  };

  return (
    <Modal open={open} onClose={onClose} title="اعمال پروفیل آستانه روی جایگاه" size="sm">
      <form className="stack" onSubmit={submit}>
        <label className="ps-field">
          <span className="ps-field__label">پروفیل استاندارد</span>
          <select className="ps-input" value={profileId || profiles[0]?.id || ''} onChange={(e) => setProfileId(e.target.value)}>
            {profiles.map((p) => (
              <option key={p.id} value={p.id}>
                {p.name} — {p.summary ?? ''}
              </option>
            ))}
          </select>
        </label>

        <label className="ps-field">
          <span className="ps-field__label">جایگاه هدف</span>
          <select className="ps-input" value={slotId || slots[0]?.id || ''} onChange={(e) => setSlotId(e.target.value)}>
            {slots.map((s) => (
              <option key={s.id} value={s.id}>
                {s.name} ({s.code})
              </option>
            ))}
          </select>
        </label>

        <div className="row" style={{ justifyContent: 'flex-end' }}>
          <Button variant="ghost" onClick={onClose}>انصراف</Button>
          <Button type="submit" loading={busy}>اعمال پروفیل</Button>
        </div>
      </form>
    </Modal>
  );
}

export function SubscriptionsModal({
  open,
  onClose,
  subscriptions,
  groups,
  canEdit,
  onChanged,
}: {
  open: boolean;
  onClose: () => void;
  subscriptions: AlertSubscription[];
  groups: SensorGroup[];
  canEdit: boolean;
  onChanged: (next: AlertSubscription[]) => void;
}) {
  const { push } = useToast();
  const [groupId, setGroupId] = useState<string>('');
  const [minSev, setMinSev] = useState<'CRITICAL' | 'WARNING'>('CRITICAL');
  const [channels, setChannels] = useState<('in_app' | 'sms' | 'email')[]>(['in_app', 'sms']);
  const [busy, setBusy] = useState(false);

  const toggleChannel = (ch: 'in_app' | 'sms' | 'email') => {
    setChannels((prev) => (prev.includes(ch) ? (prev.length > 1 ? prev.filter((c) => c !== ch) : prev) : [...prev, ch]));
  };

  const handleAdd = async (e: FormEvent) => {
    e.preventDefault();
    if (!canEdit) return;
    setBusy(true);
    try {
      const created = await api<AlertSubscription>('/alert-subscriptions/', {
        method: 'POST',
        body: {
          group_id: groupId || null,
          min_severity: minSev,
          channels,
          is_enabled: true,
        },
      });
      onChanged([created, ...subscriptions]);
      push({ title: 'اشتراک اعلان ثبت شد', tone: 'fill' });
    } catch (err) {
      push({ title: 'خطا در ثبت اشتراک', detail: errorMessage(err), tone: 'warn' });
    } finally {
      setBusy(false);
    }
  };

  const handleDelete = async (id: string) => {
    if (!canEdit) return;
    try {
      await api(`/alert-subscriptions/${id}/`, { method: 'DELETE' });
      onChanged(subscriptions.filter((s) => s.id !== id));
      push({ title: 'اشتراک حذف شد', tone: 'fill' });
    } catch (err) {
      push({ title: 'خطا در حذف اشتراک', detail: errorMessage(err), tone: 'warn' });
    }
  };

  return (
    <Modal open={open} onClose={onClose} title="اشتراک‌های ارسال اعلان" subtitle="تنظیم کانال‌های پیامک، ایمیل و درون‌برنامه‌ای" size="md">
      <div className="stack">
        <div className="al-list">
          {subscriptions.map((sub) => (
            <div key={sub.id} className="al-item">
              <div>
                <div className="al-item__title">{sub.scope_label ?? 'دامنه سازمانی'}</div>
                <div className="al-item__sub">
                  حداقل شدت: <Ltr>{sub.min_severity}</Ltr> · کانال‌ها: <Ltr>{sub.channels.join(' + ')}</Ltr>
                </div>
              </div>
              <Button size="sm" variant="ghost" locked={!canEdit} onClick={() => void handleDelete(sub.id)}>
                حذف
              </Button>
            </div>
          ))}
        </div>

        <form className="stack" onSubmit={handleAdd} style={{ borderTop: '1px solid var(--hair)', paddingTop: 12 }}>
          <div className="sd-form-grid">
            <label className="ps-field">
              <span className="ps-field__label">محدوده اشتراک</span>
              <select className="ps-input" value={groupId} onChange={(e) => setGroupId(e.target.value)} disabled={!canEdit}>
                <option value="">کل سازمان</option>
                {groups.map((g) => (
                  <option key={g.id} value={g.id}>{g.name}</option>
                ))}
              </select>
            </label>
            <label className="ps-field">
              <span className="ps-field__label">حداقل شدت</span>
              <select className="ps-input" value={minSev} onChange={(e) => setMinSev(e.target.value as 'CRITICAL' | 'WARNING')} disabled={!canEdit}>
                <option value="CRITICAL">فقط بحرانی (CRITICAL)</option>
                <option value="WARNING">هشدار و بحرانی (WARNING+)</option>
              </select>
            </label>
          </div>

          <div className="al-chips-pick">
            {(
              [
                ['in_app', 'درون‌برنامه‌ای'],
                ['sms', 'پیامک (SMS)'],
                ['email', 'ایمیل'],
              ] as const
            ).map(([ch, lbl]) => {
              const active = channels.includes(ch);
              return (
                <Button
                  key={ch}
                  size="sm"
                  variant={active ? 'primary' : 'line'}
                  locked={!canEdit}
                  onClick={() => toggleChannel(ch)}
                >
                  {active ? <Icon name="check" size="sm" /> : null}
                  {lbl}
                </Button>
              );
            })}
          </div>

          <div className="row" style={{ justifyContent: 'flex-end' }}>
            <Button variant="ghost" onClick={onClose}>بستن</Button>
            <Button type="submit" loading={busy} locked={!canEdit}>
              <Icon name="plus" size="sm" />
              افزودن اشتراک
            </Button>
          </div>
        </form>
      </div>
    </Modal>
  );
}
