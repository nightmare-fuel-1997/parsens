import { useEffect, useState, type FormEvent } from 'react';
import type { RocConfig, RocConfigResponse, SlotThreshold } from '../../api/types';
import { Button } from '../ui/Button';
import { Modal } from '../ui/Modal';
import { Ltr } from '../ui/primitives';
import { SegmentedControl } from '../ui/SegmentedControl';
import { useToast } from '../ui/Toast';
import { api } from '../../lib/api';
import { errorMessage } from '../../lib/errors';

type ConfigTab = 'threshold' | 'roc';

const TABS = [
  { value: 'threshold', label: 'آستانه‌های دما و رطوبت' },
  { value: 'roc', label: 'محافظ هوشمند Auto-RoC' },
] as const;

interface SlotConfigModalProps {
  open: boolean;
  onClose: () => void;
  slotId: string;
  slotName: string;
  initialThreshold?: SlotThreshold;
  initialRoc?: RocConfig | null;
  onThresholdSaved: (saved: SlotThreshold) => void;
  onRocSaved: (saved: RocConfigResponse) => void;
}

export function SlotConfigModal({
  open,
  onClose,
  slotId,
  slotName,
  initialThreshold,
  initialRoc,
  onThresholdSaved,
  onRocSaved,
}: SlotConfigModalProps) {
  const { push } = useToast();
  const [tab, setTab] = useState<ConfigTab>('threshold');
  const [busy, setBusy] = useState(false);

  // Threshold form state
  const [minVal, setMinVal] = useState('10');
  const [maxVal, setMaxVal] = useState('28');
  const [hysteresis, setHysteresis] = useState('0.5');
  const [breachSec, setBreachSec] = useState('120');
  const [thrEnabled, setThrEnabled] = useState(true);

  // Auto-RoC form state
  const [rocEnabled, setRocEnabled] = useState(true);
  const [rocTemp, setRocTemp] = useState('0.8');
  const [exitRatio, setExitRatio] = useState('0.3');
  const [settlingHold, setSettlingHold] = useState('30');
  const [maxLiveDur, setMaxLiveDur] = useState('180');
  const [lockoutSec, setLockoutSec] = useState('600');

  useEffect(() => {
    if (!open) return;
    setMinVal(initialThreshold?.min_value != null ? String(initialThreshold.min_value) : '');
    setMaxVal(initialThreshold?.max_value != null ? String(initialThreshold.max_value) : '');
    setHysteresis(initialThreshold?.hysteresis != null ? String(initialThreshold.hysteresis) : '0.5');
    setBreachSec(initialThreshold?.breach_duration_sec != null ? String(initialThreshold.breach_duration_sec) : '120');
    setThrEnabled(initialThreshold?.is_enabled ?? initialThreshold?.enabled ?? true);

    setRocEnabled(initialRoc?.enabled ?? true);
    setRocTemp(String(initialRoc?.thresholds?.temp ?? initialRoc?.rate_limit ?? 0.8));
    setExitRatio(String(initialRoc?.exit_ratio ?? 0.3));
    setSettlingHold(String(initialRoc?.settling_hold_sec ?? 30));
    setMaxLiveDur(String(initialRoc?.max_live_duration_sec ?? 180));
    setLockoutSec(String(initialRoc?.lockout_cooldown_sec ?? 600));
  }, [open, initialThreshold, initialRoc]);

  const submitThreshold = async (e: FormEvent) => {
    e.preventDefault();
    setBusy(true);
    try {
      const saved = await api<SlotThreshold>('/thresholds/', {
        method: 'POST',
        body: {
          slot_id: slotId,
          metric_code: 'temp',
          min_value: minVal.trim() === '' ? null : Number(minVal),
          max_value: maxVal.trim() === '' ? null : Number(maxVal),
          hysteresis: Number(hysteresis),
          breach_duration_sec: Number(breachSec),
          severity: 'CRITICAL',
          is_enabled: thrEnabled,
        },
      });
      onThresholdSaved(saved);
      push({ title: 'آستانه ذخیره شد', detail: `قوانین دما برای «${slotName}» به‌روزرسانی شد.`, tone: 'fill' });
      onClose();
    } catch (err) {
      push({ title: 'خطا در ذخیره آستانه', detail: errorMessage(err), tone: 'warn' });
    } finally {
      setBusy(false);
    }
  };

  const submitRoc = async (e: FormEvent) => {
    e.preventDefault();
    setBusy(true);
    try {
      const saved = await api<RocConfigResponse>(`/slots/${slotId}/roc-config/`, {
        method: 'PUT',
        body: {
          enabled: rocEnabled,
          thresholds: { temp: Number(rocTemp) },
          exit_ratio: Number(exitRatio),
          settling_hold_sec: Number(settlingHold),
          max_live_duration_sec: Number(maxLiveDur),
          lockout_cooldown_sec: Number(lockoutSec),
        },
      });
      onRocSaved(saved);
      push({ title: 'تنظیمات Auto-RoC منتشر شد', detail: 'پیکربندی جدید به دستگاه ارسال شد.', tone: 'fill' });
      onClose();
    } catch (err) {
      push({ title: 'خطا در ذخیره Auto-RoC', detail: errorMessage(err), tone: 'warn' });
    } finally {
      setBusy(false);
    }
  };

  return (
    <Modal open={open} onClose={onClose} title="پیکربندی آستانه و Auto-RoC" subtitle={slotName} size="md">
      <div className="stack">
        <SegmentedControl label="بخش تنظیمات" options={TABS} value={tab} onChange={(v) => setTab(v as ConfigTab)} />

        {tab === 'threshold' ? (
          <form className="stack" onSubmit={submitThreshold}>
            <div className="sd-switch-row">
              <div>
                <div style={{ fontWeight: 700, fontSize: '13px', color: 'var(--text-strong)' }}>پایش آستانه دما فعال باشد</div>
                <div className="ps-hint">در صورت غیرفعالسازی، هشدار عبور از سقف/کف ثبت نمی‌شود.</div>
              </div>
              <input type="checkbox" checked={thrEnabled} onChange={(e) => setThrEnabled(e.target.checked)} aria-label="فعال بودن پایش آستانه دما" />
            </div>

            <div className="sd-form-grid">
              <label className="ps-field">
                <span className="ps-field__label">حد پایین (<Ltr>°C</Ltr>)</span>
                <input className="ps-input" dir="ltr" type="number" step="0.1" value={minVal} onChange={(e) => setMinVal(e.target.value)} />
              </label>
              <label className="ps-field">
                <span className="ps-field__label">حد بالای هشدار (<Ltr>°C</Ltr>)</span>
                <input className="ps-input" dir="ltr" type="number" step="0.1" value={maxVal} onChange={(e) => setMaxVal(e.target.value)} />
              </label>
              <label className="ps-field">
                <span className="ps-field__label">هیسترزیس (<Ltr>°C</Ltr>)</span>
                <input className="ps-input" dir="ltr" type="number" min="0" step="0.1" value={hysteresis} onChange={(e) => setHysteresis(e.target.value)} />
              </label>
              <label className="ps-field">
                <span className="ps-field__label">تأخیر پایداری (ثانیه)</span>
                <input className="ps-input" dir="ltr" type="number" min="0" max="86400" value={breachSec} onChange={(e) => setBreachSec(e.target.value)} />
              </label>
            </div>

            <div className="row" style={{ justifyContent: 'flex-end', marginTop: 4 }}>
              <Button variant="ghost" onClick={onClose}>انصراف</Button>
              <Button type="submit" loading={busy}>ذخیره آستانه</Button>
            </div>
          </form>
        ) : (
          <form className="stack" onSubmit={submitRoc}>
            <div className="sd-switch-row">
              <div>
                <div style={{ fontWeight: 700, fontSize: '13px', color: 'var(--text-strong)' }}>فعال‌بودن <Ltr>Auto-RoC</Ltr></div>
                <div className="ps-hint">گارد ۵۵–۶۰ ثانیه‌ای تست فندک و محافظت در برابر فلت‌شدن</div>
              </div>
              <input type="checkbox" checked={rocEnabled} onChange={(e) => setRocEnabled(e.target.checked)} aria-label="فعال‌بودن Auto-RoC" />
            </div>

            <div className="sd-form-grid">
              <label className="ps-field">
                <span className="ps-field__label">آستانه شتاب دما (<Ltr>°C/10s · 0.2–5.0</Ltr>)</span>
                <input className="ps-input" dir="ltr" type="number" step="0.1" min="0.2" max="5.0" value={rocTemp} onChange={(e) => setRocTemp(e.target.value)} />
              </label>
              <label className="ps-field">
                <span className="ps-field__label">نسبت خروج (<Ltr>exit_ratio · 0.1–0.8</Ltr>)</span>
                <input className="ps-input" dir="ltr" type="number" step="0.05" min="0.1" max="0.8" value={exitRatio} onChange={(e) => setExitRatio(e.target.value)} />
              </label>
              <label className="ps-field">
                <span className="ps-field__label">نگهداری پایداری (<Ltr>10–120 s</Ltr>)</span>
                <input className="ps-input" dir="ltr" type="number" min="10" max="120" value={settlingHold} onChange={(e) => setSettlingHold(e.target.value)} />
              </label>
              <label className="ps-field">
                <span className="ps-field__label">سقف زمان فعال (<Ltr>30–600 s</Ltr>)</span>
                <input className="ps-input" dir="ltr" type="number" min="30" max="600" value={maxLiveDur} onChange={(e) => setMaxLiveDur(e.target.value)} />
              </label>
              <label className="ps-field" style={{ gridColumn: '1 / -1' }}>
                <span className="ps-field__label">زمان قفل خنک‌شدن (<Ltr>lockout_cooldown_sec · 60–3600 s</Ltr>)</span>
                <input className="ps-input" dir="ltr" type="number" min="60" max="3600" value={lockoutSec} onChange={(e) => setLockoutSec(e.target.value)} />
              </label>
            </div>

            <div className="row" style={{ justifyContent: 'flex-end', marginTop: 4 }}>
              <Button variant="ghost" onClick={onClose}>انصراف</Button>
              <Button type="submit" loading={busy}>انتشار به دستگاه</Button>
            </div>
          </form>
        )}
      </div>
    </Modal>
  );
}
