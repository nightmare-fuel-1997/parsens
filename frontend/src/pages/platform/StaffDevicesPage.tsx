import { useCallback, useEffect, useMemo, useState, type FormEvent } from 'react';
import type { DeviceUnitItem, DeviceUnitState, UnitRegisterResponse } from '../../api/types';
import { usePermissions } from '../../auth/permissions';
import { Button } from '../../components/ui/Button';
import { DataTable, type Column } from '../../components/ui/DataTable';
import { Icon } from '../../components/ui/Icon';
import { Modal } from '../../components/ui/Modal';
import { Card, Ltr, Num, Pill, Skeleton, type PillTone } from '../../components/ui/primitives';
import { useToast } from '../../components/ui/Toast';
import { api } from '../../lib/api';
import { errorMessage } from '../../lib/errors';
import { faNum } from '../../lib/format';

function statePill(state: DeviceUnitState): PillTone {
  if (state === 'BOUND') return 'alert';
  if (state === 'REGISTERED') return 'line';
  return 'neutral';
}

function stateLabel(state: DeviceUnitState): string {
  if (state === 'BOUND') return 'متصل';
  if (state === 'REGISTERED') return 'ثبت‌شده در انبار';
  return 'بازنشسته';
}

export function StaffDevicesPage() {
  const perms = usePermissions();
  const { push } = useToast();

  const [units, setUnits] = useState<DeviceUnitItem[]>([]);
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState<string | null>(null);

  const [stateFilter, setStateFilter] = useState<'ALL' | DeviceUnitState>('ALL');
  const [search, setSearch] = useState('');
  const [selectedUnitId, setSelectedUnitId] = useState<string>('SP-260042');

  // Register Unit Modal
  const [registerOpen, setRegisterOpen] = useState(false);
  const [unitIdInput, setUnitIdInput] = useState('');
  const [hwIdInput, setHwIdInput] = useState('');
  const [modelInput, setModelInput] = useState('PARSENSE-TH-4G');
  const [batchInput, setBatchInput] = useState('2026-Q4-A');
  const [registering, setRegistering] = useState(false);

  // One-time secret reveal modal
  const [secretReveal, setSecretReveal] = useState<{
    title: string;
    unitId: string;
    mqttUser?: string;
    mqttPass?: string;
    claimCode?: string;
  } | null>(null);

  // Retire unit modal
  const [retireTarget, setRetireTarget] = useState<DeviceUnitItem | null>(null);
  const [retireReason, setRetireReason] = useState('');
  const [retiring, setRetiring] = useState(false);
  const [cmdBusy, setCmdBusy] = useState<string | null>(null);

  const writeHint = 'تغییرات موجودی سخت‌افزار فقط برای تیم سخت‌افزار یا مدیر پلتفرم مجاز است';

  const loadUnits = useCallback(async () => {
    setLoading(true);
    setLoadError(null);
    try {
      const res = await api<{ units: DeviceUnitItem[]; count: number }>('/platform/devices/units/');
      setUnits(res.units);
      setSelectedUnitId((prev) =>
        res.units.some((u) => u.unit_id === prev) ? prev : res.units[0]?.unit_id ?? '',
      );
    } catch (err) {
      setLoadError(errorMessage(err));
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void loadUnits();
  }, [loadUnits]);

  const counts = useMemo(() => {
    const c = { ALL: units.length, REGISTERED: 0, BOUND: 0, RETIRED: 0, pendingCfg: 0, offline: 0 };
    units.forEach((u) => {
      c[u.state] += 1;
      if (u.desired_config_version > u.applied_config_version) c.pendingCfg += 1;
      if (!u.is_online) c.offline += 1;
    });
    return c;
  }, [units]);

  const filteredUnits = useMemo(() => {
    const q = search.trim().toLowerCase();
    return units.filter((u) => {
      if (stateFilter !== 'ALL' && u.state !== stateFilter) return false;
      if (!q) return true;
      const hay = `${u.unit_id} ${u.hardware_id} ${u.slot_name ?? ''} ${u.org_name ?? ''}`.toLowerCase();
      return hay.includes(q);
    });
  }, [units, stateFilter, search]);

  const selectedUnit = useMemo(
    () => units.find((u) => u.unit_id === selectedUnitId) ?? filteredUnits[0] ?? null,
    [units, selectedUnitId, filteredUnits],
  );

  const handleRegister = async (e: FormEvent) => {
    e.preventDefault();
    if (!perms.canWriteInventory || !unitIdInput.trim() || !hwIdInput.trim()) return;
    setRegistering(true);
    try {
      const res = await api<UnitRegisterResponse>('/platform/devices/units/', {
        method: 'POST',
        body: {
          unit_id: unitIdInput.trim(),
          hardware_id: hwIdInput.trim(),
          model: modelInput.trim() || 'PARSENSE-TH-4G',
          batch: batchInput.trim() || '2026-Q4-A',
        },
      });
      setRegisterOpen(false);
      setUnitIdInput('');
      setHwIdInput('');
      setSecretReveal({
        title: 'سنسورپک جدید با موفقیت ثبت شد',
        unitId: res.unit.unit_id,
        mqttUser: res.mqtt_username,
        mqttPass: res.mqtt_password,
        claimCode: res.claim_code,
      });
      await loadUnits();
      setSelectedUnitId(res.unit.unit_id);
    } catch (err) {
      push({ title: 'خطا در ثبت سنسورپک', detail: errorMessage(err), tone: 'warn' });
    } finally {
      setRegistering(false);
    }
  };

  const handleRotateCredential = async (unit: DeviceUnitItem) => {
    if (!perms.canWriteInventory) return;
    try {
      const res = await api<{ unit_id: string; mqtt_username: string; mqtt_password: string }>(
        `/platform/devices/units/${unit.unit_id}/credential/`,
        { method: 'POST', body: { reason: 'چرخش دستی اعتبارنامه MQTT' } },
      );
      setSecretReveal({
        title: 'رمز جدید MQTT صادر شد (نمایش یک‌باره)',
        unitId: res.unit_id,
        mqttUser: res.mqtt_username,
        mqttPass: res.mqtt_password,
      });
    } catch (err) {
      push({ title: 'خطا در چرخش اعتبارنامه', detail: errorMessage(err), tone: 'warn' });
    }
  };

  const handleReissueClaim = async (unit: DeviceUnitItem) => {
    if (!perms.canWriteInventory) return;
    try {
      const res = await api<{ unit_id: string; claim_code: string }>(
        `/platform/devices/units/${unit.unit_id}/claim-code/`,
        { method: 'POST', body: { reason: 'صدور مجدد کد الحاق QR' } },
      );
      setSecretReveal({
        title: 'کد الحاق جدید صادر شد',
        unitId: res.unit_id,
        claimCode: res.claim_code,
      });
    } catch (err) {
      push({ title: 'خطا در صدور کد الحاق', detail: errorMessage(err), tone: 'warn' });
    }
  };

  const handleConfirmRetire = async (e: FormEvent) => {
    e.preventDefault();
    if (!retireTarget || !perms.canWriteInventory || !retireReason.trim()) return;
    setRetiring(true);
    try {
      await api(`/platform/devices/units/${retireTarget.unit_id}/retire/`, {
        method: 'POST',
        body: { reason: retireReason.trim() },
      });
      push({ title: 'سنسورپک بازنشسته شد', detail: retireTarget.unit_id, tone: 'default' });
      setRetireTarget(null);
      setRetireReason('');
      await loadUnits();
    } catch (err) {
      push({ title: 'خطا در بازنشستگی واحد', detail: errorMessage(err), tone: 'warn' });
    } finally {
      setRetiring(false);
    }
  };

  const handleUnitCmd = async (unit: DeviceUnitItem, action: 'DIAG' | 'REBOOT' | 'REFRESH_CFG') => {
    if (!perms.canWriteInventory) return;
    setCmdBusy(action);
    try {
      await api(`/platform/devices/units/${unit.unit_id}/command/`, {
        method: 'POST',
        body: { action },
      });
      push({
        title: `فرمان ${action} ارسال شد`,
        detail: `${unit.unit_id} · QoS 1`,
        tone: 'fill',
      });
      await loadUnits();
    } catch (err) {
      push({ title: 'خطا در ارسال فرمان', detail: errorMessage(err), tone: 'warn' });
    } finally {
      setCmdBusy(null);
    }
  };

  const exportCsv = () => {
    const cols = ['unit_id', 'hardware_id', 'state', 'org_name', 'slot_name', 'desired_cfg', 'applied_cfg', 'fw'];
    const lines = [
      cols.join(','),
      ...filteredUnits.map((u) =>
        [
          u.unit_id,
          u.hardware_id,
          u.state,
          `"${u.org_name ?? ''}"`,
          `"${u.slot_name ?? ''}"`,
          u.desired_config_version,
          u.applied_config_version,
          u.fw_version ?? '',
        ].join(','),
      ),
    ];
    const blob = new Blob(['\uFEFF' + lines.join('\n')], { type: 'text/csv;charset=utf-8;' });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = 'parsense-device-units.csv';
    a.click();
    URL.revokeObjectURL(url);
    push({ title: 'فایل موجودی سخت‌افزار دانلود شد', detail: `${filteredUnits.length} سنسورپک`, tone: 'fill' });
  };

  const columns: Column<DeviceUnitItem>[] = [
    {
      key: 'unit_id',
      header: 'شناسه دستگاه',
      render: (u) => (
        <strong style={{ color: 'var(--text-strong)', whiteSpace: 'nowrap' }}>
          <Ltr>{u.unit_id}</Ltr>
        </strong>
      ),
    },
    {
      key: 'hw',
      header: 'سریال سخت‌افزار',
      render: (u) => (
        <span className="ps-hint" style={{ whiteSpace: 'nowrap' }}>
          <Ltr>{u.hardware_id}</Ltr>
        </span>
      ),
    },
    {
      key: 'state',
      header: 'وضعیت',
      render: (u) => <Pill tone={statePill(u.state)}>{stateLabel(u.state)}</Pill>,
    },
    {
      key: 'slot',
      header: 'سازمان · جایگاه',
      render: (u) =>
        u.slot_name || u.org_name ? (
          <div className="stack" style={{ gap: 2 }}>
            <span className="ps-hint">{u.org_name}</span>
            {u.slot_name ? <strong style={{ color: 'var(--text-strong)' }}>{u.slot_name}</strong> : null}
          </div>
        ) : (
          <span className="ps-hint">—</span>
        ),
    },
    {
      key: 'cfg',
      header: 'پیکربندی',
      render: (u) => {
        const pending = u.desired_config_version > u.applied_config_version;
        const verLabel = `v${u.desired_config_version}/v${u.applied_config_version}`;
        return pending ? (
          <Pill tone="warn">
            <Ltr>{verLabel}</Ltr>
          </Pill>
        ) : u.state === 'BOUND' ? (
          <Ltr>{verLabel}</Ltr>
        ) : (
          <span className="ps-hint">—</span>
        );
      },
    },
    {
      key: 'seen',
      header: 'آخرین اتصال',
      render: (u) => (
        <div className="stack" style={{ gap: 2 }}>
          <span className="pf-online">
            <span className={['pf-dot', u.is_online ? 'pf-dot--on' : 'pf-dot--off'].join(' ')} aria-hidden="true" />
            <span>{u.is_online ? 'آنلاین' : 'آفلاین'}</span>
          </span>
          <span className="ps-hint">{u.last_seen_label ?? '—'}</span>
        </div>
      ),
    },
    {
      key: 'fw',
      header: 'نسخه نرم‌افزار',
      render: (u) => <Ltr>{u.fw_version ?? '—'}</Ltr>,
    },
  ];

  return (
    <div className="pf-wrap">
      {/* Header */}
      <Card>
        <div className="pf-head">
          <div>
            <h1 className="pf-head__title">موجودی سخت‌افزار</h1>
            <p className="pf-head__sub">
              <Num value={units.length} digits={0} /> سنسورپک کارخانه‌ای (آماده تخصیص به سازمان‌ها)
            </p>
          </div>

          <div className="pf-actions">
            <label className="pf-search">
              <Icon name="search" size="sm" />
              <input
                className="ps-input"
                type="search"
                value={search}
                onChange={(e) => setSearch(e.target.value)}
                placeholder="جستجوی شناسه دستگاه، سریال یا جایگاه..."
                aria-label="جستجوی سخت‌افزار"
              />
            </label>
            <Button variant="line" onClick={exportCsv}>
              <Icon name="download" size="sm" />
              خروجی CSV
            </Button>
            <Button
              variant="primary"
              data-tour="staff-devices-register"
              locked={!perms.canWriteInventory}
              title={!perms.canWriteInventory ? writeHint : undefined}
              onClick={() => setRegisterOpen(true)}
            >
              <Icon name="plus" size="sm" />
              ثبت سنسورپک جدید
            </Button>
          </div>
        </div>

        <div className="pf-toolbar" style={{ marginTop: 12 }}>
          <div className="pf-chips">
            {(
              [
                { k: 'ALL', l: 'همه', c: counts.ALL },
                { k: 'REGISTERED', l: 'ثبت‌شده در انبار', c: counts.REGISTERED },
                { k: 'BOUND', l: 'متصل', c: counts.BOUND },
                { k: 'RETIRED', l: 'بازنشسته', c: counts.RETIRED },
              ] as const
            ).map((ch) => (
              <button
                key={ch.k}
                type="button"
                className={['pf-chip', stateFilter === ch.k ? 'pf-chip--active' : ''].filter(Boolean).join(' ')}
                aria-pressed={stateFilter === ch.k}
                onClick={() => setStateFilter(ch.k)}
              >
                <span>{ch.l}</span>
                <span className="pf-chip__cnt">{faNum(ch.c)}</span>
              </button>
            ))}
          </div>

          <div className="row" style={{ marginInlineStart: 'auto', gap: 8 }}>
            <Pill tone="warn">
              <Num value={counts.pendingCfg} digits={0} /> پیکربندی در انتظار اعمال
            </Pill>
            <span className="ps-hint">آفلاین: <Num value={counts.offline} digits={0} /></span>
          </div>
        </div>
      </Card>

      {loadError ? (
        <Card>
          <div className="ps-notice ps-notice--warn">{loadError}</div>
        </Card>
      ) : null}

      <div className="pf-split">
        {/* Main Units Table */}
        <Card className="pf-main" data-tour="staff-devices-table">
          {loading ? (
            <div className="stack">
              <Skeleton height={48} />
              <Skeleton height={48} />
              <Skeleton height={48} />
            </div>
          ) : (
            <DataTable
              columns={columns}
              rows={filteredUnits}
              rowKey={(u) => u.unit_id}
              selectedKey={selectedUnit?.unit_id}
              onRowClick={(u) => setSelectedUnitId(u.unit_id)}
              caption="فهرست سنسورپک‌های کارخانه‌ای"
            empty={<p className="ps-hint">واحد سخت‌افزاری با این فیلتر پیدا نشد.</p>}
            renderMobileCard={(u, selected) => (
              <button
                type="button"
                className={['pf-mcard', selected ? 'pf-mcard--selected' : ''].filter(Boolean).join(' ')}
              >
                <div className="pf-mcard__top">
                  <div className="row" style={{ gap: 6 }}>
                    <strong style={{ color: 'var(--text-strong)' }}>
                      <Ltr>{u.unit_id}</Ltr>
                    </strong>
                    <Pill tone={statePill(u.state)}>{stateLabel(u.state)}</Pill>
                  </div>
                  <span className="pf-online">
                    <span className={['pf-dot', u.is_online ? 'pf-dot--on' : 'pf-dot--off'].join(' ')} aria-hidden="true" />
                    <span>{u.is_online ? 'آنلاین' : 'آفلاین'}</span>
                  </span>
                </div>
                <div className="pf-mcard__title">
                  {u.slot_name ? `${u.slot_name} · ${u.org_name ?? ''}` : u.org_name ?? 'آماده تخصیص در انبار'}
                </div>
                <div className="pf-mcard__top">
                  <span className="pf-mcard__sub">
                    <Ltr>
                      {u.hardware_id} · {u.fw_version ?? '—'}
                    </Ltr>
                  </span>
                  <span className="ps-hint">{u.last_seen_label ?? '—'}</span>
                </div>
              </button>
            )}
            />
          )}
        </Card>

        {/* Side Column: Unit Inspector + Lifecycle Timeline + DIAG */}
        <div className="pf-side">
          {selectedUnit ? (
            <>
              <Card className="pf-card-grid">
                <div className="pf-head">
                  <div>
                    <div className="ia-eyebrow">سنسورپک انتخاب‌شده</div>
                    <h2 className="pf-head__title">
                      <Ltr>{selectedUnit.unit_id}</Ltr>
                    </h2>
                  </div>
                  <Pill tone={statePill(selectedUnit.state)}>{stateLabel(selectedUnit.state)}</Pill>
                </div>

                <div className="pf-kv">
                  <span className="pf-kv__k">جایگاه</span>
                  <span className="pf-kv__v">
                    {selectedUnit.slot_name
                      ? `${selectedUnit.slot_name} · ${selectedUnit.org_name ?? ''}`
                      : 'در انبار کارخانه'}
                  </span>
                </div>
                <div className="pf-kv">
                  <span className="pf-kv__k">پیکربندی</span>
                  <span className="pf-kv__v">
                    <Pill
                      tone={
                        selectedUnit.desired_config_version > selectedUnit.applied_config_version
                          ? 'warn'
                          : 'neutral'
                      }
                    >
                      <Ltr>
                        v{selectedUnit.desired_config_version}/v{selectedUnit.applied_config_version}
                      </Ltr>
                    </Pill>{' '}
                    {selectedUnit.desired_config_version > selectedUnit.applied_config_version
                      ? 'در انتظار اعمال روی دستگاه'
                      : 'همگام با دستگاه'}
                  </span>
                </div>
                <div className="pf-kv">
                  <span className="pf-kv__k">سریال سخت‌افزار</span>
                  <span className="pf-kv__v">
                    <Ltr>{selectedUnit.hardware_id}</Ltr>
                  </span>
                </div>

                <h3 className="ia-card-head__title" style={{ marginTop: 4 }}>
                  چرخه‌ی عمر و تاریخچهٔ جایگاه
                </h3>
                <div className="pf-timeline">
                  {(selectedUnit.timeline ?? [
                    {
                      id: 'def-1',
                      state: 'REGISTERED',
                      title: 'ثبت در انبار کارخانه',
                      subtitle: `مدل ${selectedUnit.model ?? 'PARSENSE'} · برچسب QR صادر شد`,
                      jalali_time: selectedUnit.created_at?.slice(0, 10) ?? 'اخیر',
                    },
                    ...(selectedUnit.state === 'BOUND'
                      ? [
                          {
                            id: 'def-2',
                            state: 'BOUND' as const,
                            title: `اتصال به ${selectedUnit.slot_name ?? 'جایگاه'}`,
                            subtitle: selectedUnit.org_name ?? 'متصل در سازمان',
                            jalali_time: selectedUnit.last_seen_label ?? 'اخیر',
                          },
                        ]
                      : []),
                  ]).map((ev, idx, arr) => (
                    <div key={ev.id} className="pf-tl-item">
                      <div className="pf-tl-rail" aria-hidden="true">
                        <span
                          className={[
                            'pf-tl-dot',
                            ev.state === 'BOUND'
                              ? 'pf-tl-dot--bound'
                              : ev.state === 'CONFIG'
                                ? 'pf-tl-dot--config'
                                : '',
                          ]
                            .filter(Boolean)
                            .join(' ')}
                        />
                        {idx < arr.length - 1 ? <span className="pf-tl-line" /> : null}
                      </div>
                      <div className="pf-tl-body">
                        <div className="pf-tl-head">
                          <span className="pf-tl-title">{ev.title}</span>
                          <span className="ps-hint">{ev.jalali_time}</span>
                        </div>
                        <span className="ps-hint">{ev.subtitle}</span>
                        {ev.detail_note ? <div className="pf-tl-note">{ev.detail_note}</div> : null}
                      </div>
                    </div>
                  ))}
                </div>

                {/* Factory Identity Lifecycle Buttons */}
                <div className="pf-cmd-row" style={{ paddingTop: 6, borderTop: '1px solid var(--hair)' }}>
                  <Button
                    variant="line"
                    size="sm"
                    locked={!perms.canWriteInventory}
                    title={!perms.canWriteInventory ? writeHint : undefined}
                    onClick={() => void handleRotateCredential(selectedUnit)}
                  >
                    <Icon name="key" size="sm" />
                    چرخش رمز MQTT
                  </Button>
                  <Button
                    variant="line"
                    size="sm"
                    locked={!perms.canWriteInventory}
                    title={!perms.canWriteInventory ? writeHint : undefined}
                    onClick={() => void handleReissueClaim(selectedUnit)}
                  >
                    <Icon name="refresh" size="sm" />
                    کد الحاق جدید
                  </Button>
                  <Button
                    variant="ghost"
                    size="sm"
                    locked={!perms.canWriteInventory}
                    title={!perms.canWriteInventory ? writeHint : undefined}
                    disabled={selectedUnit.state === 'RETIRED'}
                    onClick={() => setRetireTarget(selectedUnit)}
                  >
                    بازنشستگی
                  </Button>
                </div>
              </Card>

              {/* Latest DIAG & Device Commands */}
              <Card className="pf-card-grid">
                <div className="pf-head">
                  <h3 className="ia-card-head__title">آخرین وضعیت سلامت دستگاه</h3>
                  <span className="ps-hint">{selectedUnit.diag?.diag_time_label ?? selectedUnit.last_seen_label}</span>
                </div>

                {selectedUnit.diag ? (
                  <div className="pf-diag-grid">
                    <div className="pf-kv">
                      <span className="pf-kv__k">قدرت سیگنال</span>
                      <span className="pf-kv__v">
                        <Num value={selectedUnit.diag.rssi} unit="dBm" digits={0} />
                      </span>
                    </div>
                    <div className="pf-kv">
                      <span className="pf-kv__k">کیفیت آنتن</span>
                      <span className="pf-kv__v">
                        <Num value={selectedUnit.diag.csq} digits={0} />
                      </span>
                    </div>
                    <div className="pf-kv">
                      <span className="pf-kv__k">نسخه نرم‌افزار</span>
                      <span className="pf-kv__v">
                        <Ltr>{selectedUnit.diag.fw}</Ltr>
                      </span>
                    </div>
                    <div className="pf-kv">
                      <span className="pf-kv__k">زمان کارکرد</span>
                      <span className="pf-kv__v">
                        <Ltr>{selectedUnit.diag.uptime}</Ltr>
                      </span>
                    </div>
                    <div className="pf-kv pf-diag-full">
                      <span className="pf-kv__k">حافظه آزاد</span>
                      <span className="pf-kv__v">
                        <Ltr>
                          {selectedUnit.diag.ram_used_kb} / {selectedUnit.diag.ram_total_kb} KB
                        </Ltr>
                      </span>
                    </div>
                    <div className="pf-kv pf-diag-full">
                      <span className="pf-kv__k">سلامت سنسورها</span>
                      <span className="pf-kv__v">
                        دما {selectedUnit.diag.temp_ok ? '✓' : '✗'} · رطوبت{' '}
                        {selectedUnit.diag.humidity_ok ? '✓' : '✗'}
                        {selectedUnit.diag.pressure_ok != null
                          ? ` · فشار ${selectedUnit.diag.pressure_ok ? '✓' : '✗'}`
                          : ''}
                      </span>
                    </div>
                  </div>
                ) : (
                  <p className="ps-hint">گزارش سلامت مستقیمی برای این سنسورپک ثبت نشده است.</p>
                )}

                <div className="ia-eyebrow">فرمان‌های دستگاه</div>
                <div className="pf-cmd-row">
                  <Button
                    variant="line"
                    size="sm"
                    locked={!perms.canWriteInventory}
                    title={!perms.canWriteInventory ? writeHint : undefined}
                    disabled={!selectedUnit.is_online}
                    loading={cmdBusy === 'DIAG'}
                    onClick={() => void handleUnitCmd(selectedUnit, 'DIAG')}
                  >
                    تست سلامت
                  </Button>
                  <Button
                    variant="line"
                    size="sm"
                    locked={!perms.canWriteInventory}
                    title={!perms.canWriteInventory ? writeHint : undefined}
                    disabled={!selectedUnit.is_online}
                    loading={cmdBusy === 'REBOOT'}
                    onClick={() => void handleUnitCmd(selectedUnit, 'REBOOT')}
                  >
                    راه‌اندازی مجدد
                  </Button>
                  <Button
                    variant="primary"
                    size="sm"
                    locked={!perms.canWriteInventory}
                    title={!perms.canWriteInventory ? writeHint : undefined}
                    disabled={!selectedUnit.is_online}
                    loading={cmdBusy === 'REFRESH_CFG'}
                    onClick={() => void handleUnitCmd(selectedUnit, 'REFRESH_CFG')}
                  >
                    همگام‌سازی تنظیمات
                  </Button>
                </div>
                <p className="ps-hint" style={{ margin: 0 }}>
                  فرمان‌ها با تحویل تضمین‌شده ارسال می‌شوند و نتیجه در ثبت وقایع ذخیره می‌گردد.
                </p>
              </Card>
            </>
          ) : null}
        </div>
      </div>

      {/* Register Unit Modal */}
      <Modal
        open={registerOpen}
        onClose={() => setRegisterOpen(false)}
        title="ثبت سنسورپک جدید در انبار"
        subtitle="پس از ثبت، شناسه کاربری/رمز MQTT و کد الحاق یک‌بار نمایش داده می‌شوند."
        size="sm"
      >
        <form className="stack pf-field" onSubmit={handleRegister}>
          <label className="ps-field">
            <span className="ps-field__label">شناسه یکتای دستگاه</span>
            <input
              className="ps-input"
              dir="ltr"
              value={unitIdInput}
              onChange={(e) => setUnitIdInput(e.target.value)}
              placeholder="SP-260180"
              required
            />
          </label>
          <label className="ps-field">
            <span className="ps-field__label">سریال سخت‌افزار</span>
            <input
              className="ps-input"
              dir="ltr"
              value={hwIdInput}
              onChange={(e) => setHwIdInput(e.target.value)}
              placeholder="STM32-4G-0A90F1"
              required
            />
          </label>
          <label className="ps-field">
            <span className="ps-field__label">مدل سخت‌افزار</span>
            <input
              className="ps-input"
              dir="ltr"
              value={modelInput}
              onChange={(e) => setModelInput(e.target.value)}
            />
          </label>
          <label className="ps-field">
            <span className="ps-field__label">سری تولید (Batch)</span>
            <input
              className="ps-input"
              dir="ltr"
              value={batchInput}
              onChange={(e) => setBatchInput(e.target.value)}
            />
          </label>
          <div className="row" style={{ justifyContent: 'flex-end' }}>
            <Button variant="ghost" onClick={() => setRegisterOpen(false)}>
              انصراف
            </Button>
            <Button type="submit" loading={registering}>
              ثبت و صدور اعتبارنامه
            </Button>
          </div>
        </form>
      </Modal>

      {/* One-time Secret Reveal Modal */}
      <Modal
        open={Boolean(secretReveal)}
        onClose={() => setSecretReveal(null)}
        title={secretReveal?.title ?? 'اطلاعات محرمانه'}
        subtitle={secretReveal ? `شناسه سنسورپک: ${secretReveal.unitId}` : undefined}
        size="sm"
      >
        {secretReveal ? (
          <div className="stack">
            <div className="ps-notice ps-notice--warn">
              این مقادیر فقط یک بار نمایش داده می‌شوند؛ قبل از بستن پنجره آن‌ها را ذخیره کنید.
            </div>
            {secretReveal.mqttUser ? (
              <div className="pf-secret-box">
                <span className="ps-hint">MQTT Username</span>
                <div className="pf-secret-val" dir="ltr">
                  {secretReveal.mqttUser}
                </div>
                <span className="ps-hint">MQTT Password</span>
                <div className="pf-secret-val" dir="ltr">
                  {secretReveal.mqttPass}
                </div>
              </div>
            ) : null}
            {secretReveal.claimCode ? (
              <div className="pf-secret-box">
                <span className="ps-hint">کد اتصال (برای اسکن توسط نصاب)</span>
                <div className="pf-secret-val" dir="ltr">
                  {secretReveal.claimCode}
                </div>
              </div>
            ) : null}
            <div className="row" style={{ justifyContent: 'flex-end' }}>
              <Button variant="primary" onClick={() => setSecretReveal(null)}>
                ذخیره کردم، بستن
              </Button>
            </div>
          </div>
        ) : null}
      </Modal>

      {/* Retire Unit Modal */}
      <Modal
        open={Boolean(retireTarget)}
        onClose={() => setRetireTarget(null)}
        title="بازنشستگی سنسورپک"
        subtitle={retireTarget?.unit_id}
        size="sm"
      >
        <form className="stack pf-field" onSubmit={handleConfirmRetire}>
          <p style={{ margin: 0 }}>
            اعتبارنامه اتصال دستگاه غیرفعال شده و وضعیت آن به «بازنشسته» تغییر می‌یابد.
          </p>
          <label className="ps-field">
            <span className="ps-field__label">دلیل بازنشستگی (الزامی)</span>
            <input
              className="ps-input"
              value={retireReason}
              onChange={(e) => setRetireReason(e.target.value)}
              placeholder="مثلاً خرابی کانال رطوبت یا آسیب فیزیکی"
              required
            />
          </label>
          <div className="row" style={{ justifyContent: 'flex-end' }}>
            <Button variant="ghost" onClick={() => setRetireTarget(null)}>
              انصراف
            </Button>
            <Button type="submit" loading={retiring}>
              تأیید و بازنشستگی
            </Button>
          </div>
        </form>
      </Modal>
    </div>
  );
}
