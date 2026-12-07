import { useEffect, useState, type FormEvent } from 'react';
import type { OrgMemberItem, OrgRoleValue, SensorGroup } from '../../api/types';
import { api } from '../../lib/api';
import { errorMessage } from '../../lib/errors';
import { Button } from '../ui/Button';
import { Modal } from '../ui/Modal';
import { SegmentedControl } from '../ui/SegmentedControl';
import { useToast } from '../ui/Toast';

const ROLE_OPTIONS: readonly { value: OrgRoleValue; label: string }[] = [
  { value: 'owner', label: 'مالک' },
  { value: 'operator', label: 'اپراتور' },
  { value: 'viewer', label: 'ناظر' },
];

export function InviteMemberModal({
  open,
  onClose,
  groups,
  onInvited,
}: {
  open: boolean;
  onClose: () => void;
  groups: SensorGroup[];
  onInvited: (member: OrgMemberItem) => void;
}) {
  const { push } = useToast();
  const [fullName, setFullName] = useState('');
  const [email, setEmail] = useState('');
  const [phone, setPhone] = useState('');
  const [role, setRole] = useState<OrgRoleValue>('operator');
  const [initialGroupId, setInitialGroupId] = useState('');
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    if (!open) return;
    setFullName('');
    setEmail('');
    setPhone('');
    setRole('operator');
    setInitialGroupId('');
  }, [open]);

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    const trimmedName = fullName.trim();
    const trimmedEmail = email.trim();
    const trimmedPhone = phone.trim();
    if (!trimmedName || (!trimmedEmail && !trimmedPhone)) {
      push({ title: 'ایمیل یا شماره موبایل لازم است', tone: 'warn' });
      return;
    }

    const parts = trimmedName.split(/\s+/);
    const firstName = parts[0] ?? trimmedName;
    const lastName = parts.slice(1).join(' ');
    const fallbackUsername =
      trimmedEmail.split('@')[0] ||
      trimmedPhone.replace(/[^0-9]/g, '') ||
      `member-${Date.now()}`;

    setBusy(true);
    try {
      const created = await api<OrgMemberItem>('/org/members/', {
        method: 'POST',
        body: {
          username: fallbackUsername,
          first_name: firstName,
          last_name: lastName,
          display_name: trimmedName,
          email: trimmedEmail || null,
          phone_number: trimmedPhone || null,
          role,
        },
      });

      if (initialGroupId) {
        await api(`/org/members/${created.member_id}/scopes/`, {
          method: 'PUT',
          body: { scopes: [{ group_id: initialGroupId, role }] },
        });
      }

      onInvited(created);
      push({ title: 'عضو جدید به سازمان اضافه شد', detail: created.display_name || created.username, tone: 'fill' });
      onClose();
    } catch (err) {
      push({ title: 'خطا در دعوت عضو', detail: errorMessage(err), tone: 'warn' });
    } finally {
      setBusy(false);
    }
  };

  return (
    <Modal
      open={open}
      onClose={onClose}
      title="دعوت عضو جدید به سازمان"
      subtitle="نقش و محدوده‌ی دسترسی اولیه را مشخص کنید."
      size="sm"
    >
      <form className="mb-modal-fields" onSubmit={submit}>
        <label className="ps-field">
          <span className="ps-field__label">نام و نام خانوادگی</span>
          <input
            className="ps-input"
            value={fullName}
            onChange={(e) => setFullName(e.target.value)}
            placeholder="مثلاً کیانوش تهرانی"
            required
          />
        </label>

        <label className="ps-field">
          <span className="ps-field__label">ایمیل سازمانی</span>
          <input
            className="ps-input"
            type="email"
            dir="ltr"
            value={email}
            onChange={(e) => setEmail(e.target.value)}
            placeholder="k.tehrani@sepehr-cold.ir"
          />
        </label>

        <label className="ps-field">
          <span className="ps-field__label">شماره موبایل (برای ورود OTP پیامکی)</span>
          <input
            className="ps-input"
            type="tel"
            dir="ltr"
            value={phone}
            onChange={(e) => setPhone(e.target.value)}
            placeholder="+989120000000"
          />
        </label>

        <div className="ps-field">
          <span className="ps-field__label">نقش در سازمان</span>
          <SegmentedControl
            label="نقش در سازمان"
            options={ROLE_OPTIONS}
            value={role}
            onChange={(v) => setRole(v as OrgRoleValue)}
          />
        </div>

        <label className="ps-field">
          <span className="ps-field__label">محدوده‌ی دسترسی اولیه</span>
          <select
            className="ps-input"
            value={initialGroupId}
            onChange={(e) => setInitialGroupId(e.target.value)}
          >
            <option value="">کل سازمان (همه جایگاه‌ها)</option>
            {groups.map((g) => (
              <option key={g.id} value={g.id}>
                {g.name}
              </option>
            ))}
          </select>
        </label>

        <div className="row" style={{ justifyContent: 'flex-end', marginTop: 4 }}>
          <Button variant="ghost" onClick={onClose}>
            انصراف
          </Button>
          <Button type="submit" loading={busy}>
            ارسال دعوت و ثبت عضو
          </Button>
        </div>
      </form>
    </Modal>
  );
}
