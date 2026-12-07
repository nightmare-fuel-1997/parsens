export type ProvisioningStatus =
  | 'PENDING_INSTALL'
  | 'PENDING_INSTALLATION'
  | 'INSTALLED_ACTIVE'
  | 'PROVISIONED'
  | 'OFFLINE_LOS'
  | 'SENSOR_FAULT'
  | 'SUSPENDED'
  | 'DECOMMISSIONED';

export interface SensorGroup {
  id: string;
  org_id: string;
  name: string;
  description?: string | null;
  slot_count?: number;
  created_at: string;
}

export interface RocConfig {
  enabled?: boolean;
  thresholds?: {
    temp?: number;
    humidity?: number;
    pressure?: number;
    [metric: string]: number | undefined;
  };
  exit_ratio?: number;
  settling_hold_sec?: number;
  max_live_duration_sec?: number;
  lockout_cooldown_sec?: number;
  window_sec?: number;
  grace_sec?: number;
  rate_limit?: number;
  [key: string]: unknown;
}

export interface RocConfigResponse {
  slot_id: string | number;
  roc_config: RocConfig;
  config_version: number | null;
  published: boolean;
}

export interface HardwareHistoryItem {
  id: string | number;
  slot_id: string | number;
  unit_id: string;
  hardware_id: string;
  installed_at: string;
  installed_jalali?: string;
  removed_at: string | null;
  removed_jalali?: string | null;
  replace_reason: string | null;
}

export interface DevicePhoto {
  id: string | number;
  slot_id: string | number;
  file_url: string;
  description: string | null;
  is_primary: boolean;
  uploaded_at: string | null;
}

export interface DeviceCommand {
  command_id: string;
  slot_id: string | number;
  unit_id: string;
  action: 'DIAG' | 'REBOOT' | 'REFRESH_CFG' | string;
  params: Record<string, unknown>;
  status: string;
  result: Record<string, unknown> | null;
  error_detail: string | null;
  created_at: string | null;
  ack_at: string | null;
  completed_at: string | null;
  expires_at: string;
}

export interface SensorSlot {
  id: string;
  org_id: string;
  group_id: string | null;
  group_name: string | null;
  name: string;
  code: string;
  location_note: string | null;
  active_unit_id: string | null;
  hardware_id: string | null;
  provisioning_status: ProvisioningStatus;
  supported_metrics: string[];
  report_interval_sec: number;
  roc_config: RocConfig | null;
  last_diag: Record<string, unknown> | null;
  last_diag_at: string | null;
  created_at: string;
}

export interface TelemetryPoint {
  server_received_ts: string;
  device_ts: string | null;
  jalali_ts: string;
  slot_id: string;
  unit_id: string | null;
  metrics: Record<string, number | null>;
  sensor_errors: string[];
  clock_drift: number | null;
}

export type AlertSeverity = 'CRITICAL' | 'WARNING' | 'INFO';
export type AlertStatus =
  | 'ACTIVE'
  | 'ACTIVE_TIER_1'
  | 'ACTIVE_TIER_2'
  | 'ACTIVE_TIER_3'
  | 'ACKNOWLEDGED'
  | 'RESOLVED';

export interface AlertItem {
  alert_id: string;
  slot_id: string;
  slot_name: string;
  group_id?: string | null;
  group_name?: string | null;
  slot_code?: string | null;
  alert_type: string;
  metric_code: string;
  severity: AlertSeverity | string;
  status: AlertStatus | string;
  trigger_value: number | null;
  threshold_value: number | null;
  message: string;
  triggered_at: string;
  jalali_triggered_at: string;
  escalated_tier2_at: string | null;
  escalated_tier3_at: string | null;
  acknowledged_at: string | null;
  acknowledged_by?: string | null;
  ack_note?: string | null;
  resolved_at: string | null;
  resolved_reason: string | null;
}

export interface ThresholdProfile {
  id: string;
  name: string;
  description: string | null;
  rules: Record<string, { min?: number | null; max?: number | null; hysteresis?: number | null }>;
  summary?: string;
  created_at: string | null;
}

export interface AlertSubscription {
  id: string;
  user_id: number;
  group_id: string | null;
  slot_id: string | null;
  scope_label?: string;
  min_severity: AlertSeverity | string;
  channels: ('in_app' | 'sms' | 'email')[];
  is_enabled: boolean;
}

export interface SlotThreshold {
  id: string;
  slot_id: string;
  profile_id?: string | number | null;
  metric_code: string;
  min_value: number | null;
  max_value: number | null;
  breach_duration_sec?: number | null;
  hysteresis?: number | null;
  severity?: AlertSeverity | string;
  is_enabled?: boolean;
  roc_limit?: number | null;
  grace_sec?: number | null;
  enabled?: boolean;
}

export interface MaintenanceMute {
  id: string;
  org_id: string;
  group_id: string | null;
  slot_id: string | null;
  reason: string;
  starts_at: string;
  ends_at: string;
  ends_at_jalali?: string;
  is_active: boolean;
}

export type InstallationRequestStatus =
  | 'PENDING_REVIEW'
  | 'APPROVED'
  | 'SCHEDULED'
  | 'COMPLETED'
  | 'REJECTED'
  | 'CANCELLED';

export interface InstallationRequest {
  id: string;
  org_id: string;
  requested_by_id: string;
  requested_slot_count: number;
  notes: string | null;
  status: InstallationRequestStatus | string;
  rejection_reason: string | null;
  reviewed_at: string | null;
  created_at: string;
  code?: string;
  created_jalali?: string;
  title?: string;
  group_name?: string | null;
  target_slot_name?: string | null;
  installer_name?: string | null;
  scanned_unit_code?: string | null;
  claim_code_ok?: boolean;
  threshold_profile_name?: string | null;
  threshold_profile_temp?: number | null;
  session_active?: boolean;
  session_remaining_sec?: number | null;
  session_duration_sec?: number | null;
  session_start_clock?: string | null;
  session_end_clock?: string | null;
  hardware_swap_label?: string | null;
  requested_by_label?: string | null;
}

export interface MetricHourlyAggregate {
  bucket_hr: string;
  jalali_bucket: string;
  slot_id: string | number;
  metric_key: string;
  avg_val: number | null;
  min_val: number | null;
  max_val: number | null;
  stddev_val: number | null;
  sample_count: number;
  high_variance: boolean | null;
}

export interface SlotReportRow {
  slot_id: string | number;
  slot_name: string;
  slot_code: string | null;
  group_id: string | number | null;
  avg: number | null;
  min: number | null;
  max: number | null;
  out_of_range_min: number;
  alert_count: number;
  completeness_pct: number;
}

export type TelemetryRange = '1h' | '24h' | '7d' | '180d';
export type ReportPreset = 'today' | '7d' | '30d';
export type ReportMetric = 'temp' | 'humidity' | 'pressure';

export interface SlotsTelemetrySummaryResponse {
  items: Record<
    string,
    {
      latest: TelemetryPoint | null;
      series: TelemetryPoint[];
    }
  >;
}

export interface ReportSummaryDay {
  label: string;
  min: number | null;
  avg: number | null;
  max: number | null;
  alerts: number;
}

export interface ReportSummaryResponse {
  span_label: string;
  start_iso: string;
  threshold_value: number | null;
  kpis: {
    avg: number | null;
    min: number | null;
    max: number | null;
    alerts: number;
  };
  days: ReportSummaryDay[];
  slots: SlotReportRow[];
}

export interface RecentExportItem {
  id: string;
  format: 'XLSX' | 'CSV';
  scope_label: string;
  created_jalali: string;
}

export type OrgRoleValue = 'owner' | 'operator' | 'viewer';
export type AuthMethodKind = 'email' | 'sms' | 'password';

export interface OrgMemberItem {
  member_id: number;
  user_id: number;
  username: string;
  display_name?: string;
  email: string | null;
  phone_number: string | null;
  role: OrgRoleValue;
  is_active: boolean;
  joined_at: string | null;
  joined_jalali?: string;
  last_active_label?: string;
  auth_methods?: AuthMethodKind[];
  scope_labels?: string[];
}

export interface RoleScopeItem {
  id: string | number;
  role: OrgRoleValue;
  group_id: string | null;
  slot_id: string | null;
  assigned_at: string | null;
}

export interface RoleScopesResponse {
  member_id: number;
  user_id: number;
  scopes: RoleScopeItem[];
}

export interface PendingInvitation {
  id: string;
  contact: string;
  role: OrgRoleValue;
  sent_jalali: string;
  status: 'PENDING';
}

export type AuditActorCategory = 'staff' | 'member' | 'system';

export interface AuditLogItem {
  id: string;
  timestamp: string;
  jalali_timestamp: string;
  actor_id: number | null;
  actor_username: string | null;
  actor_display_name?: string;
  actor_category?: AuditActorCategory;
  action: string;
  action_title_fa?: string;
  summary_fa?: string;
  ip_address: string | null;
  group_id: string | number | null;
  slot_id: string | number | null;
  slot_name?: string | null;
  details: Record<string, unknown> | null;
}

export interface ReconciliationSummary {
  day: string;
  jalali_day?: string;
  org_id: string;
  provisioned_slots: number;
  telemetry_rows: number;
  alerts_triggered: number;
  open_alerts: number;
  commands_issued: number;
  commands_timed_out: number;
}

export interface PlatformOrgItem {
  org_id: string;
  name: string;
  national_id?: string | null;
  contact_email: string | null;
  contact_phone: string | null;
  owner_contact_masked?: string;
  is_active: boolean;
  created_at: string | null;
  created_jalali?: string;
  group_count?: number;
  slot_count?: number;
  online_count?: number;
  offline_count?: number;
  open_alert_count?: number;
  has_open_support_session?: boolean;
}

export type DeviceUnitState = 'REGISTERED' | 'BOUND' | 'RETIRED';

export interface DeviceUnitLifecycleEvent {
  id: string;
  state: DeviceUnitState | 'CONFIG';
  title: string;
  subtitle: string;
  detail_note?: string | null;
  jalali_time: string;
}

export interface DeviceUnitItem {
  unit_id: string;
  hardware_id: string;
  state: DeviceUnitState;
  model: string | null;
  fw_version: string | null;
  batch: string | null;
  slot_id: string | number | null;
  slot_name?: string | null;
  org_name?: string | null;
  desired_config_version: number;
  applied_config_version: number;
  credential_active: boolean;
  is_online?: boolean;
  last_seen_label?: string;
  created_at: string | null;
  bound_at: string | null;
  retired_at: string | null;
  diag?: {
    rssi: number;
    csq: number;
    fw: string;
    uptime: string;
    ram_used_kb: number;
    ram_total_kb: number;
    temp_ok: boolean;
    humidity_ok: boolean;
    pressure_ok: boolean | null;
    diag_time_label: string;
  } | null;
  timeline?: DeviceUnitLifecycleEvent[];
}

export interface UnitRegisterResponse {
  unit: DeviceUnitItem;
  mqtt_username: string;
  mqtt_password: string;
  claim_code: string;
}

export interface InstallationJobItem {
  id: string | number;
  org_id: string;
  org_name?: string;
  request_id: string | number | null;
  request_code?: string;
  assigned_installer_id: number;
  installer_name?: string;
  status: 'ASSIGNED' | 'IN_PROGRESS' | 'COMPLETED' | string;
  slots_bound_count: number;
  target_slot_count?: number;
  notes: string | null;
  created_at: string | null;
  created_jalali?: string;
  completed_at: string | null;
}

export interface SupportSessionRecord {
  id: string;
  org_id: string;
  org_name: string;
  group_label?: string;
  staff_name: string;
  staff_role: string;
  incident_id: string;
  reason: string;
  mode: 'read_only' | 'owner_approved';
  started_clock: string;
  remaining_sec: number;
  is_active: boolean;
}

export interface PlatformAuditLogItem {
  id: string;
  timestamp: string;
  jalali_timestamp: string;
  actor_username: string | null;
  actor_display_name?: string;
  actor_role?: string;
  action: string;
  action_title_fa?: string;
  target_type: 'organization' | 'device_unit' | 'support_session' | 'installation_job' | string;
  target_id: string | null;
  summary_fa?: string;
  ip_address: string | null;
  details: Record<string, unknown> | null;
}
