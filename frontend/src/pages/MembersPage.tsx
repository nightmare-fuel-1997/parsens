import { useCallback, useEffect, useMemo, useState } from 'react';
import type {
  AuthMethodKind,
  OrgMemberItem,
  OrgRoleValue,
  PendingInvitation,
  RoleScopeItem,
  RoleScopesResponse,
  SensorGroup,
  SensorSlot,
} from '../api/types';
import { useAuth } from '../auth/AuthContext';
import { usePermissions } from '../auth/permissions';
import { InviteMemberModal } from '../components/members/InviteMemberModal';
import { Button } from '../components/ui/Button';
import { Card, Ltr, Num, Pill, Skeleton, type PillTone } from '../components/ui/primitives';
import { DataTable, type Column } from '../components/ui/DataTable';
import { Icon } from '../components/ui/Icon';
import { Modal } from '../components/ui/Modal';
import { SegmentedControl } from '../components/ui/SegmentedControl';
import { useToast } from '../components/ui/Toast';
import { api } from '../lib/api';
import { errorMessage } from '../lib/errors';
import { idKey } from '../lib/slotStatus';

const ROLE_OPTIONS: readonly { value: OrgRoleValue; label: string }[] = [
  { value: 'owner', label: 'مالک' },
  { value: 'operator', label: 'اپراتور' },
  { value: 'viewer', label: 'ناظر' },
];

const ROLE_META: Record<
  OrgRoleValue,
  { fa: string; en: string; desc: string; pillTone: PillTone }
> = {
  owner: {
    fa: 'مالک',
    en: 'owner',
    desc: 'دسترسی کامل و مدیریت اعضا',
    pillTone: 'alert',
  },
  operator: {
    fa: 'اپراتور',
    en: 'operator',
    desc: 'آستانه، فرمان و تأیید هشدار',
    pillTone: 'accent',
  },
  viewer: {
    fa: 'ناظر',
    en: 'viewer',
    desc: 'فقط مشاهده و خروجی',
    pillTone: 'neutral',
  },
};

const CAPABILITIES: { key: string; label: string; minRole: 'viewer' | 'operator' | 'owner' }[] = [
  { key: 'view', label: 'مشاهده تله‌متری زنده و گزارش‌ها', minRole: 'viewer' },
  { key: 'edit-slot', label: 'ویرایش نام و توضیحات جایگاه', minRole: 'operator' },
  { key: 'threshold', label: 'تغییر آستانه و تنظیمات جهش سریع', minRole: 'operator' },
  { key: 'cmd', label: 'فرمان DIAG / REBOOT و سکوت هشدار', minRole: 'operator' },
  { key: 'members', label: 'مدیریت اعضا و درخواست نصب', minRole: 'owner' },
];

function roleAllows(role: OrgRoleValue, minRole: 'viewer' | 'operator' | 'owner'): boolean {
  if (minRole === 'viewer') return true;
  if (minRole === 'operator') return role === 'operator' || role === 'owner';
  return role === 'owner';
}

function initialsOf(name: string): string {
  const parts = name.trim().split(/\s+/).filter(Boolean);
  if (parts.length >= 2) return `${parts[0][0] ?? ''}${parts[parts.length - 1][0] ?? ''}`;
  return (parts[0] ?? 'ک').slice(0, 2);
}

function authSummary(methods?: AuthMethodKind[]): string {
  if (!methods || !methods.length) return 'ایمیل';
  const labels = methods.map((m) => (m === 'password' ? 'رمز عبور' : m === 'sms' ? 'پیامک OTP' : 'ایمیل'));
  return labels.join(' و ');
}

function authIconFor(kind: AuthMethodKind): { icon: 'mail' | 'phone' | 'key'; label: string } {
  if (kind === 'sms') return { icon: 'phone', label: 'ورود پیامکی OTP' };
  if (kind === 'password') return { icon: 'key', label: 'ورود با رمز عبور' };
  return { icon: 'mail', label: 'ورود با ایمیل' };
}

function maskPhone(phone?: string | null): string {
  if (!phone) return '';
  if (phone.length >= 11) return `${phone.slice(0, 6)}***${phone.slice(-4)}`;
  return phone;
}

export function MembersPage() {
  const { user } = useAuth();
  const perms = usePermissions();
  const { push } = useToast();

  const [members, setMembers] = useState<OrgMemberItem[]>([]);
  const [invitations, setInvitations] = useState<PendingInvitation[]>([]);
  const [groups, setGroups] = useState<SensorGroup[]>([]);
  const [slots, setSlots] = useState<SensorSlot[]>([]);
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState<string | null>(null);

  const [search, setSearch] = useState('');
  const [roleFilter, setRoleFilter] = useState<'ALL' | OrgRoleValue>('ALL');
  const [showInactive, setShowInactive] = useState(false);

  const [selectedId, setSelectedId] = useState<number | null>(null);
  const [scopesLoading, setScopesLoading] = useState(false);
  const [serverScopes, setServerScopes] = useState<RoleScopeItem[]>([]);

  // Inspector draft state
  const [draftRole, setDraftRole] = useState<OrgRoleValue>('operator');
  const [orgWide, setOrgWide] = useState(true);
  const [draftGroups, setDraftGroups] = useState<Set<string>>(() => new Set());
  const [draftSlots, setDraftSlots] = useState<Set<string>>(() => new Set());
  const [expandedGroups, setExpandedGroups] = useState<Set<string>>(() => new Set(['grp-karaj-pharma']));

  const [saving, setSaving] = useState(false);
  const [inviteOpen, setInviteOpen] = useState(false);
  const [deactivateTarget, setDeactivateTarget] = useState<OrgMemberItem | null>(null);
  const [deactivating, setDeactivating] = useState(false);

  const lockHint = perms.lockedBySupportSession
    ? 'در حالت مشاهده پشتیبانی امکان تغییر اعضای سازمان وجود ندارد'
    : 'فقط مالک سازمان امکان مدیریت اعضا و دسترسی‌ها را دارد';

  const loadAll = useCallback(async () => {
    setLoading(true);
    setLoadError(null);
    try {
      const isMockMode = import.meta.env.DEV && import.meta.env.MODE === 'mock';
      const [mList, gList, sList, invList] = await Promise.all([
        api<OrgMemberItem[]>('/org/members/'),
        api<SensorGroup[]>('/groups/'),
        api<SensorSlot[]>('/slots/'),
        isMockMode
          ? api<PendingInvitation[]>('/org/invitations/').catch(() => [] as PendingInvitation[])
          : Promise.resolve([] as PendingInvitation[]),
      ]);
      setMembers(Array.isArray(mList) ? mList : []);
      setGroups(Array.isArray(gList) ? gList : []);
      setSlots(Array.isArray(sList) ? sList : []);
      setInvitations(Array.isArray(invList) ? invList : []);
      setSelectedId((prev) => {
        if (prev && mList.some((m) => m.member_id === prev)) return prev;
        const preferred = mList.find((m) => m.username === 's.ahmadi' && m.is_active);
        return preferred?.member_id ?? mList.find((m) => m.is_active)?.member_id ?? mList[0]?.member_id ?? null;
      });
    } catch (err) {
      setLoadError(errorMessage(err));
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void loadAll();
  }, [loadAll, user?.org_id]);

  const selectedMember = useMemo(
    () => members.find((m) => m.member_id === selectedId) ?? null,
    [members, selectedId],
  );

  const hydrateDraft = useCallback((member: OrgMemberItem, scopes: RoleScopeItem[]) => {
    setDraftRole(member.role);
    if (!scopes.length) {
      setOrgWide(true);
      setDraftGroups(new Set());
      setDraftSlots(new Set());
      return;
    }
    setOrgWide(false);
    const gSet = new Set<string>();
    const sSet = new Set<string>();
    scopes.forEach((sc) => {
      if (sc.group_id != null) gSet.add(idKey(sc.group_id));
      if (sc.slot_id != null) sSet.add(idKey(sc.slot_id));
    });
    setDraftGroups(gSet);
    setDraftSlots(sSet);

    // Ensure groups whose individual slots are assigned start expanded.
    setExpandedGroups((prev) => {
      const next = new Set(prev);
      slots.forEach((sl) => {
        if (sl.group_id != null && sSet.has(idKey(sl.id))) next.add(idKey(sl.group_id));
      });
      return next;
    });
  }, [slots]);

  useEffect(() => {
    if (!selectedMember) return;
    let alive = true;
    setScopesLoading(true);
    api<RoleScopesResponse>(`/org/members/${selectedMember.member_id}/scopes/`)
      .then((res) => {
        if (!alive) return;
        setServerScopes(res.scopes);
        hydrateDraft(selectedMember, res.scopes);
      })
      .catch((err) => {
        if (!alive) return;
        push({ title: 'خطا در بارگذاری محدوده دسترسی', detail: errorMessage(err), tone: 'warn' });
      })
      .finally(() => {
        if (alive) setScopesLoading(false);
      });
    return () => {
      alive = false;
    };
  }, [selectedMember?.member_id, hydrateDraft, push]);

  const activeMembers = useMemo(() => members.filter((m) => m.is_active), [members]);
  const roleCounts = useMemo(() => {
    const counts = { owner: 0, operator: 0, viewer: 0 };
    activeMembers.forEach((m) => {
      counts[m.role] += 1;
    });
    return counts;
  }, [activeMembers]);

  const filteredMembers = useMemo(() => {
    const q = search.trim().toLowerCase();
    return members.filter((m) => {
      if (!showInactive && !m.is_active) return false;
      if (roleFilter !== 'ALL' && m.role !== roleFilter) return false;
      if (!q) return true;
      const hay = [
        m.display_name ?? '',
        m.username,
        m.email ?? '',
        m.phone_number ?? '',
        ...(m.scope_labels ?? []),
      ]
        .join(' ')
        .toLowerCase();
      return hay.includes(q);
    });
  }, [members, showInactive, roleFilter, search]);

  const isSelf = Boolean(selectedMember && user && selectedMember.user_id === user.id);
  const canEditSelected = Boolean(
    perms.canManageMembers && selectedMember && selectedMember.is_active && !isSelf,
  );

  const isDirty = useMemo(() => {
    if (!selectedMember) return false;
    if (draftRole !== selectedMember.role) return true;
    if (serverScopes.length === 0) {
      return !orgWide;
    }
    if (orgWide) return true;
    const srvGroups = new Set(serverScopes.map((s) => s.group_id).filter((v) => v != null).map(idKey));
    const srvSlots = new Set(serverScopes.map((s) => s.slot_id).filter((v) => v != null).map(idKey));
    if (srvGroups.size !== draftGroups.size || srvSlots.size !== draftSlots.size) return true;
    for (const g of draftGroups) if (!srvGroups.has(g)) return true;
    for (const s of draftSlots) if (!srvSlots.has(s)) return true;
    return false;
  }, [selectedMember, draftRole, serverScopes, orgWide, draftGroups, draftSlots]);

  const slotsByGroup = useMemo(() => {
    const map = new Map<string, SensorSlot[]>();
    slots.forEach((s) => {
      const key = s.group_id != null ? idKey(s.group_id) : '__ungrouped__';
      const arr = map.get(key) ?? [];
      arr.push(s);
      map.set(key, arr);
    });
    return map;
  }, [slots]);

  const toggleOrgWide = () => {
    if (!canEditSelected) {
      push({ title: isSelf ? 'تغییر دسترسی حساب خودتان مجاز نیست' : lockHint, tone: 'warn' });
      return;
    }
    if (orgWide) {
      setOrgWide(false);
    } else {
      setOrgWide(true);
      setDraftGroups(new Set());
      setDraftSlots(new Set());
    }
  };

  const toggleGroupScope = (groupId: string) => {
    if (!canEditSelected) {
      push({ title: isSelf ? 'تغییر دسترسی حساب خودتان مجاز نیست' : lockHint, tone: 'warn' });
      return;
    }
    setOrgWide(false);
    setDraftGroups((prev) => {
      const next = new Set(prev);
      if (next.has(groupId)) next.delete(groupId);
      else next.add(groupId);
      return next;
    });
    // Clear redundant child slot overrides under this group when toggled at group level
    const groupSlotIds = new Set((slotsByGroup.get(groupId) ?? []).map((s) => idKey(s.id)));
    if (groupSlotIds.size) {
      setDraftSlots((prev) => {
        const next = new Set(prev);
        groupSlotIds.forEach((id) => next.delete(id));
        return next;
      });
    }
  };

  const toggleSlotScope = (slot: SensorSlot) => {
    if (!canEditSelected) {
      push({ title: isSelf ? 'تغییر دسترسی حساب خودتان مجاز نیست' : lockHint, tone: 'warn' });
      return;
    }
    setOrgWide(false);
    const gKey = slot.group_id != null ? idKey(slot.group_id) : '';
    if (gKey && draftGroups.has(gKey)) {
      setDraftGroups((prev) => {
        const next = new Set(prev);
        next.delete(gKey);
        return next;
      });
    }
    const sKey = idKey(slot.id);
    setDraftSlots((prev) => {
      const next = new Set(prev);
      if (next.has(sKey)) next.delete(sKey);
      else next.add(sKey);
      return next;
    });
  };

  const toggleExpand = (groupId: string) => {
    setExpandedGroups((prev) => {
      const next = new Set(prev);
      if (next.has(groupId)) next.delete(groupId);
      else next.add(groupId);
      return next;
    });
  };

  const handleSaveMember = async () => {
    if (!selectedMember || !canEditSelected) return;
    if (!orgWide && draftGroups.size === 0 && draftSlots.size === 0) {
      push({ title: 'حداقل یک گروه یا جایگاه یا کل سازمان را انتخاب کنید', tone: 'warn' });
      return;
    }

    setSaving(true);
    try {
      if (draftRole !== selectedMember.role) {
        await api<OrgMemberItem>(`/org/members/${selectedMember.member_id}/`, {
          method: 'PATCH',
          body: { role: draftRole },
        });
      }
      const nextScopePayload = orgWide
        ? []
        : [
            ...[...draftGroups].map((gid) => ({ group_id: gid, role: draftRole })),
            ...[...draftSlots].map((sid) => ({ slot_id: sid, role: draftRole })),
          ];
      const scopeRes = await api<RoleScopesResponse>(`/org/members/${selectedMember.member_id}/scopes/`, {
        method: 'PUT',
        body: { scopes: nextScopePayload },
      });
      const refreshedList = await api<OrgMemberItem[]>('/org/members/');
      setMembers(refreshedList);
      setServerScopes(scopeRes.scopes);
      const updated = refreshedList.find((m) => m.member_id === selectedMember.member_id);
      if (updated) hydrateDraft(updated, scopeRes.scopes);
      push({
        title: 'دسترسی و محدوده عضو ذخیره شد',
        detail: selectedMember.display_name ?? selectedMember.username,
        tone: 'fill',
      });
    } catch (err) {
      push({ title: 'خطا در ذخیره دسترسی‌ها', detail: errorMessage(err), tone: 'warn' });
    } finally {
      setSaving(false);
    }
  };

  const confirmDeactivate = async () => {
    if (!deactivateTarget || !perms.canManageMembers) return;
    setDeactivating(true);
    try {
      await api(`/org/members/${deactivateTarget.member_id}/deactivate/`, { method: 'POST' });
      setMembers((prev) =>
        prev.map((m) => (m.member_id === deactivateTarget.member_id ? { ...m, is_active: false } : m)),
      );
      push({
        title: 'عضو غیرفعال شد',
        detail: `${deactivateTarget.display_name ?? deactivateTarget.username} دیگر به این سازمان دسترسی ندارد.`,
        tone: 'default',
      });
      setDeactivateTarget(null);
    } catch (err) {
      push({ title: 'خطا در غیرفعالسازی عضو', detail: errorMessage(err), tone: 'warn' });
    } finally {
      setDeactivating(false);
    }
  };

  const columns: Column<OrgMemberItem>[] = [
    {
      key: 'member',
      header: 'عضو',
      render: (m) => {
        const displayName = m.display_name ?? m.username;
        const contact = m.phone_number ? maskPhone(m.phone_number) : m.email ?? m.username;
        return (
          <div className={['mb-person', !m.is_active ? 'mb-inactive-row' : ''].filter(Boolean).join(' ')}>
            <span className={`mb-avatar mb-avatar--${m.role}`} aria-hidden="true">
              {initialsOf(displayName)}
            </span>
            <div className="mb-person__info">
              <span className="mb-person__name">
                <span>{displayName}</span>
                {user && m.user_id === user.id ? <Pill tone="line">شما</Pill> : null}
                {!m.is_active ? <Pill tone="neutral">غیرفعال</Pill> : null}
              </span>
              <span className="mb-person__sub">
                <Ltr>{contact}</Ltr>
              </span>
            </div>
          </div>
        );
      },
    },
    {
      key: 'role',
      header: 'نقش',
      render: (m) => {
        const meta = ROLE_META[m.role];
        return <Pill tone={meta.pillTone}>{meta.fa}</Pill>;
      },
    },
    {
      key: 'scopes',
      header: 'محدوده دسترسی',
      render: (m) => (
        <div className="mb-scopes">
          {(m.scope_labels ?? ['کل سازمان']).map((lbl) => (
            <Pill key={lbl} tone={lbl === 'کل سازمان' ? 'neutral' : 'line'}>
              {lbl}
            </Pill>
          ))}
        </div>
      ),
    },
    {
      key: 'auth',
      header: 'روش ورود',
      render: (m) => (
        <span className="mb-auth-icons" aria-label={authSummary(m.auth_methods)}>
          {(m.auth_methods ?? ['email']).map((kind) => {
            const info = authIconFor(kind);
            return (
              <span key={kind} className="mb-auth-tag" title={info.label}>
                <Icon name={info.icon} size="sm" label={info.label} />
              </span>
            );
          })}
        </span>
      ),
    },
    {
      key: 'last',
      header: 'آخرین فعالیت',
      render: (m) => <span className="ps-hint">{m.last_active_label ?? 'اخیر'}</span>,
    },
  ];

  const ungroupedSlots = slotsByGroup.get('__ungrouped__') ?? [];

  return (
    <div className="mb-wrap">
      {/* Page Header */}
      <Card>
        <div className="mb-top">
          <div>
            <h1 className="mb-top__title">اعضا و دسترسی‌ها</h1>
            <p className="mb-top__sub">
              <Num value={activeMembers.length} digits={0} /> عضو فعال
              {invitations.length > 0 ? (
                <>
                  {' '}
                  · <Num value={invitations.length} digits={0} /> دعوت در انتظار
                </>
              ) : null}
            </p>
          </div>

          <div className="mb-top__controls">
            <label className="mb-search">
              <Icon name="search" size="sm" />
              <input
                className="ps-input"
                type="search"
                value={search}
                onChange={(e) => setSearch(e.target.value)}
                placeholder="جستجوی عضو..."
                aria-label="جستجوی عضو"
              />
            </label>
            <Button
              variant="primary"
              locked={!perms.canManageMembers}
              title={!perms.canManageMembers ? lockHint : undefined}
              onClick={() => setInviteOpen(true)}
            >
              <Icon name="plus" size="sm" />
              دعوت عضو
            </Button>
          </div>
        </div>
      </Card>

      {loadError ? (
        <Card>
          <div className="stack">
            <div className="ps-notice ps-notice--warn">{loadError}</div>
            <div>
              <Button variant="line" onClick={() => void loadAll()}>
                تلاش مجدد
              </Button>
            </div>
          </div>
        </Card>
      ) : null}

      <div className="mb-layout">
        {/* Main Column: Role KPI Summary + Members List */}
        <div className="mb-main">
          <div className="mb-role-kpis" role="region" aria-label="خلاصه نقش‌های سازمان">
            {(['owner', 'operator', 'viewer'] as const).map((rKey) => {
              const meta = ROLE_META[rKey];
              const isSelected = roleFilter === rKey;
              return (
                <button
                  key={rKey}
                  type="button"
                  className={['mb-kpi', isSelected ? 'mb-kpi--active' : ''].filter(Boolean).join(' ')}
                  aria-pressed={isSelected}
                  onClick={() => setRoleFilter((prev) => (prev === rKey ? 'ALL' : rKey))}
                >
                  <div className="mb-kpi__head">
                    <span className="mb-kpi__role">{meta.fa}</span>
                    <span className="mb-kpi__count">
                      <Num value={roleCounts[rKey]} digits={0} />
                    </span>
                  </div>
                  <p className="mb-kpi__desc">{meta.desc}</p>
                </button>
              );
            })}
          </div>

          <Card>
            <div className="mb-list-head">
              <h2 className="mb-list-head__title">فهرست اعضا</h2>
              <div className="mb-list-filters">
                {roleFilter !== 'ALL' ? (
                  <button
                    type="button"
                    className="mb-chip mb-chip--active"
                    onClick={() => setRoleFilter('ALL')}
                  >
                    فیلتر: {ROLE_META[roleFilter].fa}
                    <Icon name="close" size="sm" />
                  </button>
                ) : null}
                <button
                  type="button"
                  className={['mb-chip', showInactive ? 'mb-chip--active' : ''].filter(Boolean).join(' ')}
                  aria-pressed={showInactive}
                  onClick={() => setShowInactive((v) => !v)}
                >
                  نمایش غیرفعال‌ها
                </button>
              </div>
            </div>

            {loading ? (
              <div className="stack">
                <Skeleton height={52} />
                <Skeleton height={52} />
                <Skeleton height={52} />
              </div>
            ) : (
              <DataTable
                columns={columns}
                rows={filteredMembers}
                rowKey={(m) => m.member_id}
                selectedKey={selectedId}
                onRowClick={(m) => setSelectedId(m.member_id)}
                caption="اعضای سازمان"
                empty={<p className="ps-hint">عضوی مطابق فیلتر فعلی پیدا نشد.</p>}
                renderMobileCard={(m, selected) => {
                  const displayName = m.display_name ?? m.username;
                  const contact = m.phone_number ? maskPhone(m.phone_number) : m.email ?? m.username;
                  const meta = ROLE_META[m.role];
                  return (
                    <button
                      type="button"
                      className={['mb-mcard', selected ? 'mb-mcard--selected' : ''].filter(Boolean).join(' ')}
                    >
                      <div className="mb-mcard__top">
                        <div className="mb-person">
                          <span className={`mb-avatar mb-avatar--${m.role}`} aria-hidden="true">
                            {initialsOf(displayName)}
                          </span>
                          <div className="mb-person__info">
                            <span className="mb-person__name">
                              <span>{displayName}</span>
                              {!m.is_active ? <Pill tone="neutral">غیرفعال</Pill> : null}
                            </span>
                            <span className="mb-person__sub">
                              <Ltr>{contact}</Ltr>
                            </span>
                          </div>
                        </div>
                        <Pill tone={meta.pillTone}>{meta.fa}</Pill>
                      </div>

                      <div className="mb-scopes">
                        {(m.scope_labels ?? ['کل سازمان']).map((lbl) => (
                          <Pill key={lbl} tone={lbl === 'کل سازمان' ? 'neutral' : 'line'}>
                            {lbl}
                          </Pill>
                        ))}
                      </div>

                      <div className="mb-mcard__foot">
                        <span>ورود: {authSummary(m.auth_methods)}</span>
                        <span>آخرین فعالیت: {m.last_active_label ?? 'اخیر'}</span>
                      </div>
                    </button>
                  );
                }}
              />
            )}

            {/* Pending invitations */}
            {invitations.map((inv) => (
              <div key={inv.id} className="mb-invite">
                <div className="mb-invite__info">
                  <span className="mb-invite__contact">
                    <Ltr>{inv.contact}</Ltr>
                  </span>
                  <span className="mb-invite__meta">
                    دعوت به‌عنوان {ROLE_META[inv.role].fa} · ارسال {inv.sent_jalali}
                  </span>
                </div>
                <div className="mb-invite__acts">
                  <Pill tone="warn">در انتظار پذیرش</Pill>
                  <Button
                    variant="line"
                    size="sm"
                    locked={!perms.canManageMembers}
                    title={!perms.canManageMembers ? lockHint : undefined}
                    onClick={() =>
                      push({
                        title: 'دعوت‌نامه دوباره ارسال شد',
                        detail: inv.contact,
                        tone: 'fill',
                      })
                    }
                  >
                    ارسال دوباره
                  </Button>
                </div>
              </div>
            ))}
          </Card>
        </div>

        {/* Left/Inspector Panel: Member Role + AccountRoleScope Tree + Capabilities */}
        <aside className="mb-inspector" aria-label="ویرایشگر نقش و محدوده دسترسی عضو">
          <Card className="mb-inspector-card">
            {loading || !selectedMember ? (
              <div className="stack">
                <Skeleton height={48} />
                <Skeleton height={38} />
                <Skeleton height={180} />
              </div>
            ) : (
              <>
                <div className="mb-prof">
                  <span className={`mb-avatar mb-avatar--lg mb-avatar--${draftRole}`} aria-hidden="true">
                    {initialsOf(selectedMember.display_name ?? selectedMember.username)}
                  </span>
                  <div style={{ minWidth: 0 }}>
                    <h2 className="mb-prof__title">
                      {selectedMember.display_name ?? selectedMember.username}
                    </h2>
                    <p className="mb-prof__sub">
                      عضو از {selectedMember.joined_jalali ?? 'اخیر'} · ورود با {authSummary(selectedMember.auth_methods)}
                    </p>
                  </div>
                </div>

                {isSelf ? (
                  <div className="ps-notice ps-notice--info">
                    تغییر نقش یا غیرفعالسازی حساب خودتان برای جلوگیری از قفل شدن سازمان مجاز نیست.
                  </div>
                ) : !selectedMember.is_active ? (
                  <div className="ps-notice ps-notice--warn">
                    این عضو غیرفعال شده است و دیگر دسترسی فعال ندارد.
                  </div>
                ) : null}

                {/* Role selector */}
                <div className="mb-sec">
                  <div className="mb-sec__label">
                    <span>نقش در سازمان</span>
                    <Pill tone={ROLE_META[draftRole].pillTone}>{ROLE_META[draftRole].fa}</Pill>
                  </div>
                  <SegmentedControl
                    label="انتخاب نقش عضو"
                    options={ROLE_OPTIONS}
                    value={draftRole}
                    onChange={(v) => {
                      if (!canEditSelected) {
                        push({
                          title: isSelf ? 'تغییر نقش حساب خودتان مجاز نیست' : lockHint,
                          tone: 'warn',
                        });
                        return;
                      }
                      setDraftRole(v as OrgRoleValue);
                    }}
                  />
                </div>

                {/* AccountRoleScope Tree */}
                <div className="mb-sec">
                  <div className="mb-sec__label">
                    <span>محدوده دسترسی بخش‌ها</span>
                    {scopesLoading ? <span className="ps-spinner" aria-hidden="true" /> : null}
                  </div>

                  <div className="mb-scope-tree">
                    <button
                      type="button"
                      role="checkbox"
                      aria-checked={orgWide}
                      disabled={!canEditSelected}
                      className={['mb-scope-btn', orgWide ? 'mb-scope-btn--checked' : ''].filter(Boolean).join(' ')}
                      onClick={toggleOrgWide}
                    >
                      <span className="mb-scope-btn__main">
                        <span className="mb-check" aria-hidden="true">
                          {orgWide ? <Icon name="check" size="sm" /> : null}
                        </span>
                        <span>کل سازمان</span>
                      </span>
                      <span className="mb-scope-btn__meta">
                        <Num value={slots.length} digits={0} /> جایگاه
                      </span>
                    </button>

                    {groups.map((grp) => {
                      const gKey = idKey(grp.id);
                      const groupSlots = slotsByGroup.get(gKey) ?? [];
                      const isChecked = !orgWide && draftGroups.has(gKey);
                      const isExpanded = expandedGroups.has(gKey);
                      return (
                        <div key={gKey} className="mb-scope-tree">
                          <div className="mb-scope-row">
                            <button
                              type="button"
                              role="checkbox"
                              aria-checked={isChecked}
                              disabled={!canEditSelected}
                              className={['mb-scope-btn', isChecked ? 'mb-scope-btn--checked' : '']
                                .filter(Boolean)
                                .join(' ')}
                              onClick={() => toggleGroupScope(gKey)}
                            >
                              <span className="mb-scope-btn__main">
                                <span className="mb-check" aria-hidden="true">
                                  {isChecked ? <Icon name="check" size="sm" /> : null}
                                </span>
                                <span>{grp.name}</span>
                              </span>
                              <span className="mb-scope-btn__meta">
                                <Num value={groupSlots.length || grp.slot_count || 0} digits={0} /> جایگاه
                              </span>
                            </button>

                            {groupSlots.length > 0 ? (
                              <button
                                type="button"
                                className="mb-expand-btn"
                                aria-expanded={isExpanded}
                                aria-label={`نمایش جایگاه‌های ${grp.name}`}
                                onClick={() => toggleExpand(gKey)}
                              >
                                <Icon name={isExpanded ? 'chevronDown' : 'chevronLeft'} size="sm" />
                              </button>
                            ) : null}
                          </div>

                          {isExpanded && groupSlots.length > 0 ? (
                            <div className="mb-scope-children">
                              {groupSlots.map((slot) => {
                                const sKey = idKey(slot.id);
                                const slotChecked = !orgWide && (isChecked || draftSlots.has(sKey));
                                return (
                                  <button
                                    key={sKey}
                                    type="button"
                                    role="checkbox"
                                    aria-checked={slotChecked}
                                    disabled={!canEditSelected}
                                    className={['mb-scope-btn', slotChecked ? 'mb-scope-btn--checked' : '']
                                      .filter(Boolean)
                                      .join(' ')}
                                    onClick={() => toggleSlotScope(slot)}
                                  >
                                    <span className="mb-scope-btn__main">
                                      <span className="mb-check" aria-hidden="true">
                                        {slotChecked ? <Icon name="check" size="sm" /> : null}
                                      </span>
                                      <span>{slot.name}</span>
                                    </span>
                                    <Ltr className="mb-scope-btn__meta">{slot.code}</Ltr>
                                  </button>
                                );
                              })}
                            </div>
                          ) : null}
                        </div>
                      );
                    })}

                    {ungroupedSlots.map((slot) => {
                      const sKey = idKey(slot.id);
                      const slotChecked = !orgWide && draftSlots.has(sKey);
                      return (
                        <button
                          key={sKey}
                          type="button"
                          role="checkbox"
                          aria-checked={slotChecked}
                          disabled={!canEditSelected}
                          className={['mb-scope-btn', slotChecked ? 'mb-scope-btn--checked' : '']
                            .filter(Boolean)
                            .join(' ')}
                          onClick={() => toggleSlotScope(slot)}
                        >
                          <span className="mb-scope-btn__main">
                            <span className="mb-check" aria-hidden="true">
                              {slotChecked ? <Icon name="check" size="sm" /> : null}
                            </span>
                            <span>{slot.name} (بدون گروه)</span>
                          </span>
                          <Ltr className="mb-scope-btn__meta">{slot.code}</Ltr>
                        </button>
                      );
                    })}
                  </div>
                </div>

                {/* Role Capability Matrix */}
                <div className="mb-sec">
                  <div className="mb-sec__label">
                    <span>مجوزهای نقش {ROLE_META[draftRole].fa}</span>
                  </div>
                  <div className="mb-matrix-box">
                    {CAPABILITIES.map((cap) => {
                      const allowed = roleAllows(draftRole, cap.minRole);
                      return (
                        <div
                          key={cap.key}
                          className={['mb-matrix-row', !allowed ? 'mb-matrix-row--denied' : '']
                            .filter(Boolean)
                            .join(' ')}
                        >
                          <span
                            className={[
                              'mb-matrix-icon',
                              allowed ? 'mb-matrix-icon--allow' : 'mb-matrix-icon--deny',
                            ].join(' ')}
                            aria-hidden="true"
                          >
                            <Icon name={allowed ? 'check' : 'close'} size="sm" />
                          </span>
                          <span>{cap.label}</span>
                        </div>
                      );
                    })}
                  </div>
                </div>

                {/* Bottom Actions */}
                <div className="mb-actions">
                  <Button
                    variant="primary"
                    locked={!perms.canManageMembers}
                    title={!perms.canManageMembers ? lockHint : undefined}
                    disabled={isSelf || !selectedMember.is_active || !isDirty}
                    loading={saving}
                    onClick={() => void handleSaveMember()}
                  >
                    ذخیره دسترسی
                  </Button>
                  <Button
                    variant="line"
                    className="mb-btn-danger"
                    locked={!perms.canManageMembers}
                    title={!perms.canManageMembers ? lockHint : undefined}
                    disabled={isSelf || !selectedMember.is_active}
                    onClick={() => setDeactivateTarget(selectedMember)}
                  >
                    غیرفعالسازی عضو
                  </Button>
                </div>
              </>
            )}
          </Card>
        </aside>
      </div>

      {/* Invite Modal */}
      <InviteMemberModal
        open={inviteOpen}
        onClose={() => setInviteOpen(false)}
        groups={groups}
        onInvited={(created) => {
          void loadAll().then(() => setSelectedId(created.member_id));
        }}
      />

      {/* Deactivate Confirmation Modal */}
      <Modal
        open={Boolean(deactivateTarget)}
        onClose={() => setDeactivateTarget(null)}
        title="غیرفعالسازی دسترسی عضو"
        size="sm"
      >
        <div className="stack">
          <p>
            آیا مطمئن هستید که می‌خواهید دسترسی{' '}
            <strong>{deactivateTarget?.display_name ?? deactivateTarget?.username}</strong> را در این سازمان غیرفعال کنید؟
          </p>
          <p className="ps-hint">
            نشست‌های فعال کاربر بسته می‌شوند و تاریخچه‌ی رخدادهای قبلی حفظ خواهد شد.
          </p>
          <div className="row" style={{ justifyContent: 'flex-end' }}>
            <Button variant="ghost" onClick={() => setDeactivateTarget(null)}>
              انصراف
            </Button>
            <Button variant="primary" loading={deactivating} onClick={() => void confirmDeactivate()}>
              تأیید و غیرفعالسازی
            </Button>
          </div>
        </div>
      </Modal>
    </div>
  );
}
