import { useEffect, useState, type FormEvent } from 'react';
import type { InstallationRequest, SensorGroup } from '../../api/types';
import { api } from '../../lib/api';
import { errorMessage } from '../../lib/errors';
import { Button } from '../ui/Button';
import { Modal } from '../ui/Modal';
import { useToast } from '../ui/Toast';

const PROFILE_OPTIONS = [
  'انبار منفی',
  'زنجیره سرد دارویی',
  'موتورخانه صنعتی',
  'سفارشی',
];

export function NewInstallRequestModal({
  open,
  onClose,
  groups,
  onCreated,
}: {
  open: boolean;
  onClose: () => void;
  groups: SensorGroup[];
  onCreated: (req: InstallationRequest) => void;
}) {
  const { push } = useToast();
  const [slotCount, setSlotCount] = useState('1');
  const [groupId, setGroupId] = useState('');
  const [profileName, setProfileName] = useState('انبار منفی');
  const [notes, setNotes] = useState('');
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    if (!open) return;
    setSlotCount('1');
    setGroupId(groups[0]?.id ?? '');
    setProfileName('انبار منفی');
    setNotes('');
  }, [open, groups]);

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    const count = Math.max(1, Math.min(500, Number(slotCount) || 1));
    if (!notes.trim()) {
      push({ title: 'لطفاً محل و توضیحات نصب را وارد کنید', tone: 'warn' });
      return;
    }

    const groupName = groups.find((g) => g.id === groupId)?.name ?? null;
    setBusy(true);
    try {
      const created = await api<InstallationRequest>('/provisioning/requests/', {
        method: 'POST',
        body: {
          requested_slot_count: count,
          notes: notes.trim(),
          group_name: groupName,
          threshold_profile_name: profileName,
        },
      });
      onCreated(created);
      push({
        title: 'درخواست نصب ثبت شد',
        detail: `${created.code ?? `IR-${created.id}`} · در انتظار بررسی تیم پارسنس`,
        tone: 'fill',
      });
      onClose();
    } catch (err) {
      push({ title: 'خطا در ثبت درخواست نصب', detail: errorMessage(err), tone: 'warn' });
    } finally {
      setBusy(false);
    }
  };

  return (
    <Modal
      open={open}
      onClose={onClose}
      title="ثبت درخواست نصب جدید"
      subtitle="پس از تأیید پشتیبانی، نصاب مجاز و شناسه سخت‌افزار به این درخواست تخصیص می‌یابد."
      size="sm"
    >
      <form className="stack ia-field" onSubmit={submit}>
        <label className="ps-field">
          <span className="ps-field__label">تعداد جایگاه مورد نیاز</span>
          <input
            className="ps-input"
            type="number"
            min={1}
            max={500}
            dir="ltr"
            value={slotCount}
            onChange={(e) => setSlotCount(e.target.value)}
            required
          />
        </label>

        <label className="ps-field">
          <span className="ps-field__label">گروه هدف (اختیاری)</span>
          <select className="ps-input" value={groupId} onChange={(e) => setGroupId(e.target.value)}>
            <option value="">ایجاد یا تخصیص هنگام نصب</option>
            {groups.map((g) => (
              <option key={g.id} value={g.id}>
                {g.name}
              </option>
            ))}
          </select>
        </label>

        <label className="ps-field">
          <span className="ps-field__label">پروفایل آستانه پیشنهادی</span>
          <select className="ps-input" value={profileName} onChange={(e) => setProfileName(e.target.value)}>
            {PROFILE_OPTIONS.map((p) => (
              <option key={p} value={p}>
                {p}
              </option>
            ))}
          </select>
        </label>

        <label className="ps-field">
          <span className="ps-field__label">توضیحات محل نصب و هماهنگی</span>
          <input
            className="ps-input"
            value={notes}
            onChange={(e) => setNotes(e.target.value)}
            placeholder="مثلاً نصب سنسور دما و رطوبت درب ۲ سردخانه"
            required
          />
        </label>

        <div className="row" style={{ justifyContent: 'flex-end' }}>
          <Button variant="ghost" onClick={onClose}>
            انصراف
          </Button>
          <Button type="submit" loading={busy}>
            ثبت درخواست نصب
          </Button>
        </div>
      </form>
    </Modal>
  );
}
