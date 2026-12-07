import { useEffect, useState, type FormEvent } from 'react';
import type { SensorGroup, SensorSlot } from '../../api/types';
import { Button } from '../ui/Button';
import { Modal } from '../ui/Modal';
import { Ltr } from '../ui/primitives';
import { useToast } from '../ui/Toast';
import { api } from '../../lib/api';
import { errorMessage } from '../../lib/errors';

export function GroupModal({
  open,
  onClose,
  editing,
  onSaved,
}: {
  open: boolean;
  onClose: () => void;
  editing: SensorGroup | null;
  onSaved: (group: SensorGroup, isEdit: boolean) => void;
}) {
  const { push } = useToast();
  const [name, setName] = useState('');
  const [description, setDescription] = useState('');
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    if (!open) return;
    setName(editing?.name ?? '');
    setDescription(editing?.description ?? '');
  }, [open, editing]);

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    if (!name.trim()) return;
    setBusy(true);
    try {
      const saved = editing
        ? await api<SensorGroup>(`/groups/${editing.id}/`, {
            method: 'PATCH',
            body: { name: name.trim(), description: description.trim() || null },
          })
        : await api<SensorGroup>('/groups/', {
            method: 'POST',
            body: { name: name.trim(), description: description.trim() || null },
          });
      onSaved(saved, Boolean(editing));
      push({ title: editing ? 'گروه ویرایش شد' : 'گروه جدید ایجاد شد', detail: saved.name, tone: 'fill' });
      onClose();
    } catch (err) {
      push({ title: 'خطا در ذخیره گروه', detail: errorMessage(err), tone: 'warn' });
    } finally {
      setBusy(false);
    }
  };

  return (
    <Modal open={open} onClose={onClose} title={editing ? 'ویرایش گروه' : 'ایجاد گروه پایش جدید'} size="sm">
      <form className="stack" onSubmit={submit}>
        <label className="ps-field">
          <span className="ps-field__label">نام گروه</span>
          <input className="ps-input" value={name} onChange={(e) => setName(e.target.value)} placeholder="مثلاً سردخانه شرق" required />
        </label>
        <label className="ps-field">
          <span className="ps-field__label">توضیحات محل یا کاربری</span>
          <input className="ps-input" value={description} onChange={(e) => setDescription(e.target.value)} placeholder="اختیاری" />
        </label>
        <div className="row" style={{ justifyContent: 'flex-end' }}>
          <Button variant="ghost" onClick={onClose}>انصراف</Button>
          <Button type="submit" loading={busy}>{editing ? 'ذخیره تغییرات' : 'ایجاد گروه'}</Button>
        </div>
      </form>
    </Modal>
  );
}

export function SlotModal({
  open,
  onClose,
  editing,
  groups,
  defaultGroupId,
  onSaved,
}: {
  open: boolean;
  onClose: () => void;
  editing: SensorSlot | null;
  groups: SensorGroup[];
  defaultGroupId: string | null;
  onSaved: (slot: SensorSlot, isEdit: boolean) => void;
}) {
  const { push } = useToast();
  const [name, setName] = useState('');
  const [groupId, setGroupId] = useState<string>('');
  const [code, setCode] = useState('');
  const [locationNote, setLocationNote] = useState('');
  const [intervalSec, setIntervalSec] = useState('60');
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    if (!open) return;
    setName(editing?.name ?? '');
    setGroupId(editing ? (editing.group_id ?? '') : (defaultGroupId ?? ''));
    setCode(editing?.code ?? '');
    setLocationNote(editing?.location_note ?? '');
    setIntervalSec(String(editing?.report_interval_sec ?? 60));
  }, [open, editing, defaultGroupId]);

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    if (!name.trim()) return;
    setBusy(true);
    try {
      const payload = {
        name: name.trim(),
        group_id: groupId || null,
        code: code.trim() || undefined,
        location_note: locationNote.trim() || null,
        report_interval_sec: Math.min(3600, Math.max(15, Number(intervalSec) || 60)),
      };
      const saved = editing
        ? await api<SensorSlot>(`/slots/${editing.id}/`, { method: 'PATCH', body: payload })
        : await api<SensorSlot>('/slots/', { method: 'POST', body: payload });
      onSaved(saved, Boolean(editing));
      push({ title: editing ? 'جایگاه به‌روزرسانی شد' : 'جایگاه منطقی ایجاد شد', detail: saved.name, tone: 'fill' });
      onClose();
    } catch (err) {
      push({ title: 'خطا در ذخیره جایگاه', detail: errorMessage(err), tone: 'warn' });
    } finally {
      setBusy(false);
    }
  };

  return (
    <Modal open={open} onClose={onClose} title={editing ? 'ویرایش جایگاه منطقی' : 'تعریف جایگاه منطقی جدید'} size="md">
      <form className="stack" onSubmit={submit}>
        <div className="sd-form-grid">
          <label className="ps-field">
            <span className="ps-field__label">نام نقطه پایش</span>
            <input className="ps-input" value={name} onChange={(e) => setName(e.target.value)} placeholder="مثلاً اتاق کمپرسور ۳" required />
          </label>
          <label className="ps-field">
            <span className="ps-field__label">گروه مکانی</span>
            <select className="ps-input" value={groupId} onChange={(e) => setGroupId(e.target.value)}>
              <option value="">بدون گروه (مستقل)</option>
              {groups.map((g) => (
                <option key={g.id} value={g.id}>{g.name}</option>
              ))}
            </select>
          </label>
          <label className="ps-field">
            <span className="ps-field__label">کد جایگاه (<Ltr>SP-...</Ltr>)</span>
            <input className="ps-input" dir="ltr" value={code} onChange={(e) => setCode(e.target.value)} placeholder="SP-260150" />
          </label>
          <label className="ps-field">
            <span className="ps-field__label">بازه ارسال گزارش (۱۵–۳۶۰۰ ثانیه)</span>
            <input className="ps-input" dir="ltr" type="number" min="15" max="3600" value={intervalSec} onChange={(e) => setIntervalSec(e.target.value)} />
          </label>
          <label className="ps-field" style={{ gridColumn: '1 / -1' }}>
            <span className="ps-field__label">یادداشت موقعیت</span>
            <input className="ps-input" value={locationNote} onChange={(e) => setLocationNote(e.target.value)} placeholder="طبقه یا مسیر دسترسی" />
          </label>
        </div>

        <div className="row" style={{ justifyContent: 'flex-end' }}>
          <Button variant="ghost" onClick={onClose}>انصراف</Button>
          <Button type="submit" loading={busy}>{editing ? 'ذخیره جایگاه' : 'ایجاد جایگاه'}</Button>
        </div>
      </form>
    </Modal>
  );
}

export function ReplaceUnitModal({
  open,
  onClose,
  slots,
  initialSlotId,
  onReplaced,
}: {
  open: boolean;
  onClose: () => void;
  slots: SensorSlot[];
  initialSlotId: string;
  onReplaced: (slotId: string, newUnitId: string) => void;
}) {
  const { push } = useToast();
  const [slotId, setSlotId] = useState(initialSlotId);
  const [newUnitId, setNewUnitId] = useState('SP-260300');
  const [claimCode, setClaimCode] = useState('CLM-8841');
  const [reason, setReason] = useState('ارتقا یا جایگزینی سخت‌افزار معیوب');
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    if (!open) return;
    setSlotId(initialSlotId || slots[0]?.id || '');
  }, [open, initialSlotId, slots]);

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    const targetId = slotId || slots[0]?.id;
    if (!targetId || !newUnitId.trim()) return;
    setBusy(true);
    try {
      await api(`/slots/${targetId}/replace-unit/`, {
        method: 'POST',
        body: {
          new_unit_id: newUnitId.trim(),
          claim_code: claimCode.trim(),
          replace_reason: reason.trim(),
        },
      });
      onReplaced(targetId, newUnitId.trim());
      push({
        title: 'تعویض سخت‌افزار انجام شد',
        detail: `واحد جدید ${newUnitId.trim()} با حفظ org_id و سوابق روی جایگاه متصل شد.`,
        tone: 'fill',
      });
      onClose();
    } catch (err) {
      push({ title: 'خطا در تعویض سخت‌افزار', detail: errorMessage(err), tone: 'warn' });
    } finally {
      setBusy(false);
    }
  };

  return (
    <Modal
      open={open}
      onClose={onClose}
      title="تعویض سخت‌افزار جایگاه"
      subtitle="نام جایگاه و تاریخچه داده‌های قبلی بدون تغییر حفظ می‌شوند"
      size="md"
    >
      <form className="stack" onSubmit={submit}>
        <label className="ps-field">
          <span className="ps-field__label">جایگاه هدف</span>
          <select className="ps-input" value={slotId} onChange={(e) => setSlotId(e.target.value)}>
            {slots.map((s) => (
              <option key={s.id} value={s.id}>
                {s.name} ({s.code})
              </option>
            ))}
          </select>
        </label>

        <div className="sd-form-grid">
          <label className="ps-field">
            <span className="ps-field__label">شناسه دستگاه جدید</span>
            <input className="ps-input" dir="ltr" value={newUnitId} onChange={(e) => setNewUnitId(e.target.value)} required />
          </label>
          <label className="ps-field">
            <span className="ps-field__label">کد اتصال دستگاه</span>
            <input className="ps-input" dir="ltr" value={claimCode} onChange={(e) => setClaimCode(e.target.value)} required />
          </label>
          <label className="ps-field" style={{ gridColumn: '1 / -1' }}>
            <span className="ps-field__label">علت تعویض</span>
            <input className="ps-input" value={reason} onChange={(e) => setReason(e.target.value)} />
          </label>
        </div>

        <div className="row" style={{ justifyContent: 'flex-end' }}>
          <Button variant="ghost" onClick={onClose}>انصراف</Button>
          <Button type="submit" loading={busy}>ثبت و انتشار پیکربندی جدید</Button>
        </div>
      </form>
    </Modal>
  );
}
