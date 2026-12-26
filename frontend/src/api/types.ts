export type Role =
  | "super_admin"
  | "domain_admin"
  | "restore_operator"
  | "viewer"
  | "entity_admin";
export type BackupType = "full" | "incremental";
export type SnapshotStatus = "complete" | "partial" | "expired" | "lost";
export type JobStatus =
  | "queued"
  | "running"
  | "succeeded"
  | "failed"
  | "cancelled";

export interface Page<T> {
  items: T[];
  total: number;
  limit: number;
  offset: number;
}

export interface RoleGrant {
  id: string;
  role: Role;
  domain_id: string | null;
  /** entity_admin: the structure (and the ones below it) the role covers. */
  org_unit_id?: string | null;
}

export interface User {
  id: string;
  username: string;
  display_name: string | null;
  email: string | null;
  auth_source: "local" | "ldap" | "oidc";
  roles: RoleGrant[];
  is_active?: boolean;
  locked_until?: string | null;
  last_login_at?: string | null;
  totp_enabled?: boolean;
  failed_logins?: number;
  created_at?: string | null;
  /** Linked directory (Active Directory) account: either password is accepted. */
  ldap_dn?: string | null;
  ldap_login?: string | null;
  ldap_upn?: string | null;
  /** /api/auth/me only. */
  totp_enrollment_required?: boolean;
  recovery_codes_left?: number;
}

export interface SessionInfo {
  user: User;
  csrf_token: string;
  totp_enrollment_required?: boolean;
}

export interface TotpSetup {
  secret: string;
  uri: string;
  qr_svg: string;
}

export type TwoFactorPolicy = "none" | "admins" | "all";

export interface Health {
  status: string;
  version: string;
}

export interface Domain {
  id: string;
  name: string;
  account_count: number;
}

export interface AccountRow {
  id: string;
  email: string;
  status: string;
  last_seen_at: string | null;
  last_backup_at: string | null;
  last_backup_status: SnapshotStatus | null;
  last_backup_type: BackupType | null;
}

export interface Snapshot {
  id: string;
  seq: number;
  backup_type: BackupType;
  status: SnapshotStatus;
  taken_at: string;
  item_count: number;
  size_bytes: number;
  new_bytes: number;
}

export interface AccountDetail {
  id: string;
  email: string;
  status: string;
  domain_id: string;
  domain: string;
  last_seen_at: string | null;
  snapshot_count: number;
  last_snapshot: Snapshot | null;
  quota_bytes?: number | null;
  used_bytes?: number | null;
  password_changed_at?: string | null;
  password_expires_at?: string | null;
  password_must_change?: boolean;
}

export interface QuotaResult {
  queued: number;
  unchanged: number;
  skipped_deleted: number;
  not_found: number;
}

export interface Job {
  bytes_done?: number | null;
  throughput_bps?: number | null;
  id: string;
  kind: string;
  status: JobStatus;
  account_id: string | null;
  account_email: string | null;
  backup_type: BackupType | null;
  restore_mode?: RestoreMode | null;
  dry_run?: boolean | null;
  source_email?: string | null;
  snapshot_seq?: number | null;
  attempts: number;
  progress: Record<string, unknown> | null;
  error: string | null;
  created_at: string;
  started_at: string | null;
  finished_at: string | null;
}

export interface CarbonioUpdate {
  agent?: string;
  checked_at: string;
  installed: number;
  available: number;
  packages: { name: string; installed: string; candidate: string }[];
  lists_at: string | null;
  error: string | null;
}

/** One Carbonio server (main or standby) as its agent sees it. */
export interface ServerDiskAlert {
  agent: string;
  pct: number;
  free: number;
  total: number;
  log_bytes: number;
  disk: boolean;
  logs: boolean;
  largest: string | null;
  largest_bytes: number;
}

export interface CarbonioServer {
  agent: string;
  role: string;
  core_version: string | null;
  available: number;
  packages: { name: string; installed: string; candidate: string }[];
  changes: { name: string; candidate: string; text: string }[];
  lists_at: string | null;
  checked_at: string | null;
  error: string | null;
}

export interface ServerVersion {
  version: string;
  commit: string | null;
  commit_date: string | null;
  installed_at: string | null;
}

/** HTTPS certificate of the CarboRewind server (GET /api/monitoring/server-certificate). */
export interface ServerCertificate {
  mode: "cloudflare" | "local_ca" | "custom";
  server_name: string | null;
  public_name: string | null;
  checked_at: string;
  severity: "ok" | "warning" | "error";
  certificates: {
    role: "public" | "server";
    name: string;
    kind: "cloudflare" | "local_ca" | "custom";
    alert_days: number;
    error: string | null;
    certificate: {
      subject: string;
      issuer: string;
      issuer_org: string | null;
      names: string[];
      not_before: string;
      not_after: string;
      days_left: number;
      serial: string;
    } | null;
  }[];
  acme: {
    domain: string | null;
    staging: boolean;
    last_success: string | null;
    next_check: string | null;
    last_attempt: {
      id: string;
      at: string | null;
      reason: string | null;
      ok: boolean;
      renewed: boolean;
      forced: boolean;
      error: string | null;
    } | null;
    output: string | null;
  } | null;
  renew_pending: { at: string; by: string; force: boolean } | null;
  /** Carbonio's certificate on each agent, as the agent reports it every hour. */
  carbonio?: CarbonioCertificate[];
  carbonio_severity?: "ok" | "warning" | "error";
}

export interface CarbonioCertificate {
  agent: string;
  agent_id: string;
  role: string;
  name: string;
  alert_days: number;
  days_left: number | null;
  checked_at: string | null;
  issuer: string | null;
  self_signed: boolean;
  not_after: string | null;
  error: string | null;
  renew_enabled: boolean;
  last_result: {
    at: string | null;
    ok: boolean | null;
    renewed: boolean | null;
    dry_run: boolean | null;
    error: string | null;
  } | null;
}

export interface AgentVersion {
  agent: string;
  role: string;
  version: string | null;
  release: string | null;
  built: string | null;
  commit: string | null;
  up_to_date: boolean | null;
  last_seen: string | null;
  update_error: string | null;
}

/** Standby server on the dashboard: figures and what is wrong first. */
export interface StandbySummary {
  agent: string;
  state: "ok" | "late" | "failing" | "paused" | "silent";
  level: "ok" | "warn" | "bad";
  accounts: number;
  synced: number;
  failed: number;
  behind: number;
  lag_seconds: number;
  last_applied_at: string | null;
}

export interface Dashboard {
  passwords_expiring?: number;
  password_alert_days?: number;
  password_filter?: string[];
  accounts: number;
  protected_24h: number;
  never_backed_up: number;
  partial_last: number;
  jobs_queued: number;
  jobs_running: number;
  /** Still to deal with: the backups that succeeded since are in jobs_recovered_24h. */
  jobs_failed_24h: number;
  jobs_recovered_24h?: number;
  standby?: StandbySummary | null;
  /** Active administrators with a password only (null: not told to this user). */
  admins_without_2fa?: number | null;
  stored_bytes: number;
  agents_active: number | null;
  last_agent_heartbeat: string | null;
  storage?: StorageReport[];
  server_disk_alerts?: ServerDiskAlert[];
  mail_used_bytes?: number;
  mail_quota_bytes?: number;
  mailboxes_nearly_full?: number;
  mailbox_alert_percent?: number;
  archived_messages?: number;
  archived_bytes?: number;
  archived_removed_bytes?: number;
  services_down?: string[];
  /** Storage maintenance in progress: when it ends (jobs on the repository wait). */
  maintenance_until?: string | null;
  blacklisted?: string[];
  carbonio_update?: CarbonioUpdate | null;
  carbonio_servers?: CarbonioServer[];
  carbonio_versions_differ?: boolean;
  stuck_mail?: StuckMail | null;
  server_version?: ServerVersion;
  agent_package?: string | null;
  agent_versions?: AgentVersion[];
  mail_queue_total?: number | null;
}

export type AnalyticsDays = 7 | 30 | 90;

export interface AnalyticsPeriod {
  succeeded: number;
  failed: number;
  partial: number;
  success_rate: number | null;
}

export interface AnalyticsEntity {
  id: string | null;
  name: string | null;
  accounts: number;
  used_bytes: number;
  stored_bytes: number;
  success_rate: number | null;
  last_backup_at: string | null;
}

/** Dashboard → Analytique: backup trends and the breakdown by direction. */
export interface Analytics {
  days: AnalyticsDays;
  org_unit_id: string | null;
  current: AnalyticsPeriod;
  previous: AnalyticsPeriod;
  avg_duration_s: number | null;
  throughput_bps: number | null;
  growth_bytes: number;
  stored_bytes: number;
  volume: { day: string; stored_bytes: number }[];
  entities: AnalyticsEntity[];
  directions: AnalyticsEntity[];
}

/** One message of the notification centre (e-mail and Telegram merged). */
export interface FeedItem {
  id: number;
  event: string;
  category: "alert" | "job" | "system";
  severity: "critical" | "warning" | "ok";
  subject: string;
  body: string;
  channels: string[];
  delivered: boolean;
  created_at: string;
}

/** Messages blocked in the mail queue for more than 24 hours. */
export interface StuckMail {
  count: number;
  oldest: string;
  queues: string[];
  partial: boolean;
  agents: string[];
}

export type RestoreMode = "new_folder" | "original";
export type ItemKind =
  | "message"
  | "contact"
  | "appointment"
  | "task"
  | "document";

export interface SnapshotFolder {
  id: number;
  parent_id: number | null;
  path: string;
  view: ItemKind;
  item_count: number;
}

export interface SnapshotItem {
  id: number;
  folder_id: number;
  kind: ItemKind;
  subject: string | null;
  sender: string | null;
  date: string | null;
  size: number;
}

export interface RestoreRequest {
  account_id: string;
  snapshot_id: string;
  target_account_id?: string;
  mode: RestoreMode;
  dry_run: boolean;
  folder_ids?: number[];
  item_ids?: number[];
}

/** `progress` of a finished restore job. */
export interface RestoreSummary {
  dry_run: boolean;
  mode: RestoreMode;
  root: string | null;
  selected: number;
  restored: number;
  present: number;
  unsupported: number;
  failed_count: number;
  folders_created: string[];
}

export type TargetType = "global" | "domain" | "account" | "accounts" | "list";

export interface RetentionRule {
  last: number;
  daily: number;
  weekly: number;
  monthly: number;
}

export interface Policy {
  id: string;
  name: string;
  target_type: TargetType;
  target_id: string | null;
  target_name: string | null;
  account_ids: string[];
  backup_type: BackupType;
  schedule: string;
  timezone: string;
  retention: RetentionRule;
  priority: number;
  enabled: boolean;
  last_run_at: string | null;
  next_run_at: string | null;
  full_schedule?: string | null;
  next_full_run_at?: string | null;
  created_at: string;
  account_count?: number;
  protected_bytes?: number;
  stored_bytes?: number;
  snapshot_count?: number;
  last_run?: PolicyRun | null;
}

/** One execution of a policy: the backups queued together (one per account). */
export interface PolicyRun {
  started_at: string;
  finished_at: string | null;
  backup_type: BackupType;
  trigger: "schedule" | "manual";
  status: "running" | "succeeded" | "partial" | "failed" | "cancelled";
  accounts: number;
  succeeded: number;
  failed: number;
  pending: number;
  read_bytes: number;
  new_bytes: number;
  size_bytes: number;
}

export interface AccountGroup {
  value: string | null;
  count: number;
  used_bytes: number;
  stored_bytes: number;
}

export interface SavedView {
  id: string;
  page: string;
  name: string;
  query: string;
  shared: boolean;
  owner: string;
  mine: boolean;
  created_at: string;
}

export interface PolicyInput {
  name: string;
  target_type: TargetType;
  target_id: string | null;
  account_ids?: string[];
  backup_type: BackupType;
  schedule: string;
  timezone: string;
  retention: RetentionRule;
  enabled: boolean;
  /** Full backups on a second schedule; "" removes it. */
  full_schedule?: string | null;
}

/** Row of ``GET /api/accounts`` (all fields, see the column picker). */
export interface AccountItem {
  id: string;
  email: string;
  domain_id: string;
  domain: string;
  status: string;
  display_name: string | null;
  first_name: string | null;
  last_name: string | null;
  aliases: string[];
  cos: string | null;
  quota_bytes: number | null;
  used_bytes: number | null;
  usage_pct: number | null;
  is_admin: boolean;
  last_login_at: string | null;
  carbonio_created_at: string | null;
  last_seen_at: string | null;
  password_changed_at?: string | null;
  password_expires_at?: string | null;
  password_must_change?: boolean;
  last_backup_at: string | null;
  last_backup_status: SnapshotStatus | null;
  last_backup_type: BackupType | null;
  snapshot_count: number;
  stored_bytes: number | null;
  policies: string[];
  lists?: string[];
  org_unit_id?: string | null;
  org_unit?: string | null;
  /** Structures from the top down to the account's own one. */
  org_path?: string[];
  profile?: Record<string, string>;
}

export type FieldType = "text" | "number" | "date" | "choice" | "boolean";

export interface AccountFacets {
  domains: { id: string; name: string }[];
  cos: string[];
  fields: Record<string, FieldType>;
  groupable?: string[];
}

export interface BulkRestoreRequest {
  account_ids?: string[];
  q?: string | null;
  filters?: string[];
  before?: string | null;
  mode: "original" | "new_folder";
  dry_run: boolean;
}

export interface BulkRestoreResult {
  run: string | null;
  queued: number;
  no_snapshot: number;
  busy: number;
  refused: number;
  unknown: string[];
}

export interface AccountExportRequest {
  q: string | null;
  filters: string[];
  sort: string;
  order: "asc" | "desc";
  columns: { key: string; label: string }[];
  format: "xlsx" | "csv";
}

export interface BulkBackupResult {
  queued: number;
  skipped_busy: number;
  skipped_deleted: number;
}

export interface NotificationSettings {
  enabled: boolean;
  host: string;
  port: number;
  security: "starttls" | "ssl" | "none";
  username: string;
  password_set: boolean;
  sender: string;
  recipients: string[];
  events: Record<string, boolean>;
  digest_hour: number;
  timezone: string;
  language: "fr" | "en";
  fallback_enabled?: boolean;
  fallback_host?: string;
  fallback_port?: number;
  fallback_security?: "starttls" | "ssl" | "none";
  fallback_username?: string;
  fallback_password_set?: boolean;
  fallback_sender?: string;
  secret_key_configured: boolean;
}

export type NotificationSettingsInput = Omit<
  NotificationSettings,
  "password_set" | "secret_key_configured" | "fallback_password_set"
> & { password: string | null; fallback_password?: string | null };

export interface BlacklistSettings {
  enabled: boolean;
  ips: string[];
  zones: string[];
  interval_minutes: number;
}

export interface BlacklistResult {
  ip: string;
  zone: string;
  listed: boolean | null;
  codes: string[];
  error: string | null;
  since?: string | null;
}

export interface BlacklistStatus {
  settings: BlacklistSettings;
  checked_at: string | null;
  results: BlacklistResult[];
}

export interface TelegramSettings {
  enabled: boolean;
  token_set: boolean;
  chat_ids: string[];
  events: Record<string, boolean>;
}

export interface TelegramSettingsInput {
  enabled: boolean;
  token: string | null;
  chat_ids: string[];
  events: Record<string, boolean>;
}

export interface RestoreTestSettings {
  enabled: boolean;
  schedule: string;
  timezone: string;
  target_account_id: string | null;
  messages: number;
  cleanup: boolean;
}

export interface RestoreTestRun {
  job_id: string;
  status: JobStatus;
  source: string | null;
  seq: number | null;
  target: string;
  selected: number | null;
  restored: number | null;
  failed: number | null;
  ok: boolean | null;
  cleaned: boolean | null;
  error: string | null;
  created_at: string;
  finished_at: string | null;
}

export interface RestoreTests {
  settings: RestoreTestSettings;
  target_email: string | null;
  history: RestoreTestRun[];
}

export interface OutboxEntry {
  id: number;
  channel?: "email" | "telegram";
  event: string;
  subject: string;
  status: "pending" | "sent" | "failed";
  attempts: number;
  error: string | null;
  created_at: string;
  sent_at: string | null;
}

export interface StorageReport {
  agent: string;
  /** Dashboard only: "primary" or "standby". */
  role?: string;
  path: string;
  kind: "local" | "network";
  fstype: string | null;
  source: string | null;
  total_bytes?: number | null;
  free_bytes?: number | null;
  error?: string | null;
  reported_at: string;
  mail_store?: Omit<
    StorageReport,
    "agent" | "reported_at" | "replica" | "apply" | "mail_store"
  > | null;
  replica?: Omit<
    StorageReport,
    "agent" | "reported_at" | "replica" | "apply"
  > | null;
  apply?: {
    revision?: number | null;
    ok?: boolean | null;
    error?: string | null;
    at?: string | null;
    changed?: string[] | null;
  } | null;
}

export interface ShareSettings {
  share: string;
  username: string;
  domain: string;
  seal: boolean;
  password_set: boolean;
}

export interface ShareInput {
  share: string;
  username: string;
  password?: string | null;
  domain: string;
  seal: boolean;
}

export interface MaintenanceWindow {
  /** 0 = Monday … 6 = Sunday. */
  days: number[];
  start: string;
  end: string;
}

export interface StorageMaintenance {
  windows: MaintenanceWindow[];
  timezone: string;
  paused_until: string | null;
  active_until?: string | null;
}

export interface StorageSettings {
  revision: number;
  primary_kind: "local" | "smb" | null;
  primary_smb: ShareSettings | null;
  migrate: boolean;
  copy_02: ShareSettings | null;
  agents: Partial<StorageReport>[];
  applied: boolean;
  last_replication: {
    status: JobStatus;
    created_at: string;
    finished_at: string | null;
    progress: Record<string, unknown> | null;
    error: string | null;
  } | null;
  secret_key_configured: boolean;
}

export interface StorageSettingsInput {
  primary: { kind: "local" | "smb"; smb?: ShareInput | null; migrate: boolean };
  copy_02: ShareInput | null;
}

// ------------------------------------------------------------------ migrations

export type ImapSecurity = "ssl" | "starttls" | "none";
export type MigrationAuth = "password" | "master_plain" | "master_login";

export interface MigrationSource {
  id: string;
  name: string;
  host: string;
  port: number;
  security: ImapSecurity;
  verify_tls: boolean;
  auth_mode: MigrationAuth;
  master_username: string | null;
  master_password_set: boolean;
  master_separator: string;
  batches: number;
}

export interface MigrationSourceInput {
  name: string;
  host: string;
  port: number;
  security: ImapSecurity;
  verify_tls: boolean;
  auth_mode: MigrationAuth;
  master_username?: string | null;
  master_password?: string | null;
  master_separator?: string;
}

export interface MigrationOptions {
  root?: string | null;
  exclude_folders?: string[];
  since?: string | null;
  before?: string | null;
  purge_source?: boolean;
}

export interface MigrationBatch {
  id: string;
  name: string;
  source_id: string;
  source_name: string;
  auth_mode: MigrationAuth;
  options: MigrationOptions;
  created_at: string;
  counts: Record<string, number>;
  auto_sync_minutes?: number | null;
  auto_sync_at?: string | null;
  next_sync_at?: string | null;
}

export type MigrationStatus =
  | "new"
  | "queued"
  | "running"
  | "succeeded"
  | "failed"
  | "cancelled";

export interface MigrationStats {
  copied?: number;
  duplicates?: number;
  failed?: number;
  bytes?: number;
  total_copied?: number;
  total_bytes?: number;
  purged?: number;
  total_purged?: number;
  cancelled?: boolean;
  finished_at?: string;
  plan?: { messages: number; total: number; folders: number; at: string };
}

export interface MigrationMailbox {
  id: string;
  source_email: string;
  source_login: string | null;
  password_set: boolean;
  target_account_id: string | null;
  target_email: string | null;
  target_status: string | null;
  match: "exact" | "alias" | "local_part" | "manual" | null;
  root: string | null;
  status: MigrationStatus;
  dry_run: boolean | null;
  progress: Record<string, unknown> | null;
  stats: MigrationStats | null;
  error: string | null;
  last_run_at: string | null;
}

export interface MigrationBatchDetail extends MigrationBatch {
  mailboxes: MigrationMailbox[];
}

export interface MigrationRowInput {
  source_email: string;
  source_login?: string | null;
  password?: string | null;
  target_email?: string | null;
  root?: string | null;
}

export interface ImportReport {
  added: number;
  updated: number;
  matched: number;
  unmatched: { line: number; source: string; candidates: string[] }[];
  errors: { line: number; message: string }[];
}

export interface StartResult {
  queued: number;
  skipped: { id: string; source: string; reason: string }[];
}

// ------------------------------------------------------------------ mail traffic

export type MailPeriod = "1h" | "24h" | "7d" | "30d";

export interface MailLimits {
  enabled: boolean;
  sent_messages_hour: number;
  sent_recipients_hour: number;
  sent_messages_day: number;
  sent_recipients_day: number;
  spam_sent_day: number;
  action: "alert" | "lock";
  exempt: string[];
  block_ips?: boolean;
}

export interface MailAlert {
  id: string;
  account_id: string | null;
  email: string;
  metric: string;
  value: number;
  threshold: number;
  window_start: string;
  action: string;
  created_at: string;
  acknowledged_at: string | null;
  account_status: string | null;
  blocked_ips?: string[];
}

export interface MailOverview {
  period: MailPeriod;
  since: string;
  totals: Record<
    | "sent_messages"
    | "sent_recipients"
    | "spam_sent"
    | "spam_received"
    | "spam_senders",
    number
  >;
  top_senders: {
    email: string;
    account_id: string | null;
    status: string | null;
    messages: number;
    recipients: number;
    spam_sent: number;
  }[];
  spam_recipients: { email: string; count: number }[];
  spam_senders: {
    sender: string;
    count: number;
    ips: string[];
    last: string;
  }[];
  hourly: {
    at: string;
    sent_messages: number;
    sent_recipients: number;
    spam_received: number;
    spam_sent: number;
  }[];
  alerts: MailAlert[];
  pending_actions: {
    id: string;
    email: string;
    action: "lock" | "unlock";
    created_at: string;
  }[];
  limits: MailLimits;
  agents: { agent: string; log?: string | null; reported_at?: string }[];
}

// ------------------------------------------------------------------ monitoring

export interface MonitoringSettings {
  stale_hours: number;
  replica_max_lag_hours: number;
  integrity_enabled: boolean;
  integrity_cron: string;
  integrity_sample: number;
  integrity_timezone: string;
  mailbox_alert_percent: number;
  mailbox_alert_gb: number;
  service_down_reports: number;
  mail_queue_alert: number;
  password_alert_days?: number;
  server_disk_alert_percent?: number;
  server_log_alert_gb?: number;
}

export interface ServiceState {
  name: string;
  ok: boolean | null;
  source: "carbonio" | "port" | "mta" | "guard";
  port?: number | null;
  since?: string | null;
  detail?: string | null;
}

export interface MailTestResult {
  address: string;
  status:
    | "pending"
    | "sent"
    | "deferred"
    | "bounced"
    | "expired"
    | "error"
    | "timeout";
  relay?: string;
  detail?: string;
}

export interface MailTestReport {
  id: string;
  reason: "manual" | "after_start";
  started: string;
  done: boolean;
  ok: boolean | null;
  error: string | null;
  results: Record<string, MailTestResult>;
}

export interface AutostartReport {
  enabled: boolean;
  minutes: number;
  paused_until: string | null;
  down_since: string | null;
  note: string | null;
  last_request: { id: string; at: string; down: string[] } | null;
  last_result: {
    id: string;
    at?: string;
    ok: boolean;
    returncode?: number;
    output?: string;
    error?: string;
  } | null;
  starts_6h: number;
}

export interface ServicesView {
  agent: string;
  agent_id?: string;
  checked_at: string | null;
  stale: boolean;
  services: ServiceState[];
  down: string[];
  queue: Record<string, number> | null;
  queue_total: number | null;
  errors: string[];
  autostart?: AutostartReport | null;
  mail_test?: MailTestReport | null;
  mail_test_request?: {
    id: string;
    by: string;
    at: string;
    sent_at: string | null;
  } | null;
  certificate?: CertificateReport | null;
  cert_renew_request?: {
    id: string;
    by: string;
    at: string;
    dry_run?: boolean;
    /** No result came in time: it will not come any more. */
    expired?: boolean;
  } | null;
}

export interface CertificateInfo {
  service: string;
  port: number;
  name: string;
  subject?: string | null;
  names?: string[];
  issuer?: string | null;
  not_after?: string;
  days_left?: number;
  matches?: boolean;
  self_signed?: boolean;
  error?: string;
}

export interface CertificateReport {
  name: string;
  alert_days: number;
  renew_enabled: boolean;
  renew_days: number;
  checked_at: string | null;
  days_left: number | null;
  certificates: CertificateInfo[];
  last_request: { id: string; reason: string; at: string } | null;
  last_result: {
    id: string;
    at: string;
    ok: boolean;
    renewed: boolean;
    not_after: string | null;
    error: string | null;
    output?: string | null;
    dry_run?: boolean | null;
  } | null;
  note: string | null;
}

export type MailQueueOp = "requeue" | "hold" | "release" | "delete" | "flush";

export interface MailQueueItem {
  id: string;
  from: string;
  to: string;
  time: number | null;
  reason: string;
  origip: string;
}

export interface MailQueueDetail {
  server: string;
  queue: string;
  total: number;
  items: MailQueueItem[];
  reasons: { reason: string; count: number }[];
}

export interface MailQueueAction {
  id: string;
  op: MailQueueOp;
  queue: string | null;
  ids: string[];
  by: string;
  at: string;
  sent_at?: string | null;
  done_at?: string;
  error?: string | null;
}

export interface MailQueueAgent {
  agent_id: string;
  agent: string;
  checked_at: string | null;
  queue: Record<string, number> | null;
  queue_total: number | null;
  details: MailQueueDetail[] | null;
  pending: MailQueueAction[];
  results: (MailQueueAction & { done_at: string })[];
}

export interface MailQueueActionInput {
  agent_id: string;
  op: MailQueueOp;
  queue?: string;
  ids?: string[];
  server?: string;
  confirm?: number;
}

export interface StorageSeries {
  agent: string;
  target: "primary" | "replica" | "server";
  total_bytes: number;
  free_bytes: number;
  used_bytes: number;
  days_until_full: number | null;
  growth_per_day: number | null;
  /** Median daily growth of the disk, replication and migration days left out. */
  trend_per_day?: number | null;
  /** What the forecast is based on: mail received and sent, or the disk trend. */
  basis?: "mail" | "trend" | null;
  points: { at: string; used_bytes: number }[];
}

export interface MailVolume {
  days: number;
  mailboxes: number;
  sent_messages: number;
  sent_bytes: number;
  received_messages: number;
  received_bytes: number;
  per_day: number;
  per_month: number;
}

export interface RiskCategory {
  count: number;
  filters: string[];
  accounts: { id: string; email: string; last_backup_at: string | null }[];
}

export interface IntegrityCheck {
  job_id: string;
  status: JobStatus;
  created_at: string;
  finished_at: string | null;
  sample: number | null;
  progress: {
    checked?: number;
    corrupted_count?: number;
    manifests_checked?: number;
    manifests_corrupted?: string[];
    /** Backups no longer in the repository; absent from agents before 2.7.0. */
    missing?: number;
  } | null;
  error: string | null;
}

export interface MonitoringOverview {
  settings: MonitoringSettings;
  storage: StorageSeries[];
  mail_volume?: MailVolume | null;
  at_risk: Record<string, RiskCategory>;
  replica: {
    last_success_at: string | null;
    behind: boolean;
    lag_seconds: number;
    max_lag_hours: number;
    late: boolean;
    last_status: string | null;
    last_error: string | null;
  } | null;
  integrity: { primary: IntegrityCheck | null; replica: IntegrityCheck | null };
  next_integrity_at: string | null;
  jobs_failed_24h: Record<string, number>;
  agents: {
    name: string;
    version: string | null;
    last_heartbeat_at: string | null;
    cert_not_after: string | null;
    mail_reported_at: string | null;
  }[];
  services?: ServicesView[];
  metrics_token_configured: boolean;
}

export type ArchiveMode = "simulate" | "copy" | "archive";

export interface ArchivePolicyInput {
  name: string;
  enabled: boolean;
  mode: ArchiveMode;
  domain_ids: string[];
  account_ids: string[];
  exclude_account_ids: string[];
  older_than_days: number;
  exclude_folders: string[];
  keep_flagged: boolean;
  keep_unread: boolean;
  include_admins: boolean;
  max_per_run: number;
  schedule: string;
  timezone: string;
  retention_days: number;
}

export interface ArchivePolicy extends ArchivePolicyInput {
  id: string;
  effective_mode: ArchiveMode;
  simulation_valid: boolean;
  cutoff: string;
  criteria_changed_at: string;
  simulated_at: string | null;
  last_run_at: string | null;
  created_at: string;
  archived_count: number;
  archived_bytes: number;
}

export interface ArchiveRun {
  id: string;
  run: string | null;
  mode: ArchiveMode | null;
  policy: string | null;
  account_email: string | null;
  status: JobStatus;
  progress: {
    candidates?: number;
    candidate_bytes?: number;
    truncated?: boolean;
    archived?: number;
    archived_bytes?: number;
    removed_count?: number;
    removed_bytes?: number;
    error_count?: number;
    by_folder?: Record<string, [number, number]>;
  } | null;
  error: string | null;
  created_at: string;
  finished_at: string | null;
}

export interface ArchiveSummary {
  messages: number;
  bytes: number;
  removed_messages: number;
  removed_bytes: number;
  accounts: number;
  last_archived_at: string | null;
  legal_hold_messages?: number;
  legal_hold_accounts?: number;
}

export interface ArchivedMessage {
  id: number;
  account_id: string;
  account_email: string;
  folder_path: string;
  subject: string | null;
  sender: string | null;
  recipients: string | null;
  item_date: string | null;
  size: number;
  has_attachments: boolean;
  archived_at: string;
  removed_at: string | null;
  legal_hold?: boolean;
}

export interface ArchivedMailbox {
  account_id: string;
  account_email: string;
  messages: number;
  bytes: number;
  removed_messages: number;
  removed_bytes: number;
  legal_hold: boolean;
  oldest: string | null;
  newest: string | null;
  last_archived_at: string | null;
}

export interface LegalHold {
  account_id: string;
  account_email: string;
  messages: number;
  bytes: number;
  last_archived_at: string | null;
  pending: boolean;
}

export interface ArchiveSearch {
  account?: string;
  q?: string;
  sender?: string;
  recipient?: string;
  folder?: string;
  date_from?: string;
  date_to?: string;
  removed?: string;
  legal_hold?: string;
  limit?: number;
  offset?: number;
}

export interface OpenedMessage {
  status: JobStatus;
  error: string | null;
  message: {
    subject: string | null;
    from: string | null;
    to: string | null;
    cc: string | null;
    date: string | null;
    text: string;
    truncated: boolean;
    html_only: boolean;
    attachments: { name: string | null; content_type: string; size: number }[];
    size: number;
  } | null;
}

export interface AgentTuningInput {
  max_concurrent_accounts: number;
  max_bandwidth_mbps: number;
  max_load_per_cpu: number;
  min_free_gb_local: number;
  min_free_percent_local: number;
  min_free_gb_network: number;
  service_monitor: boolean;
  service_ports: Record<string, number>;
  mail_monitor: boolean;
  autostart_enabled: boolean;
  autostart_minutes: number;
  mail_test_after_start: boolean;
  mail_test_internal: string;
  mail_test_external: string;
  cert_monitor: boolean;
  cert_name: string;
  cert_alert_days: number;
  cert_renew_enabled: boolean;
  cert_renew_days: number;
}

export interface AgentTuning extends AgentTuningInput {
  revision: number;
  agents: { name: string; applied: { revision: number; at: string } | null }[];
}

export interface BlockedIp {
  ip: string;
  ptr: string | null;
  domain: string | null;
  failed_mailbox: number;
  failed_smtp: number;
  suspended: number;
  last_suspended_at: string | null;
  recently_blocked: boolean;
  blocked_until?: string | null;
  first_seen: string;
  last_seen: string;
  last_seen_exact?: boolean;
  accounts: string[];
  trusted?: boolean;
  pending?: "trust" | "untrust" | null;
  firewall?: boolean;
}

export interface IpAction {
  id: string;
  ip: string;
  action: "trust" | "untrust";
  restart_mailbox?: boolean;
  status: "pending" | "done" | "failed";
  error: string | null;
  created_at: string;
  done_at: string | null;
}

export interface LoginFilter {
  config: {
    safe_ips: string[];
    max_failed: number | null;
    block_minutes: number | null;
    task_minutes: number | null;
    at: string | null;
  } | null;
  actions: IpAction[];
}

export interface LoginSecurity {
  period: MailPeriod;
  since: string;
  totals: {
    ips: number;
    failed: number;
    blocked: number;
    blocked_now?: number;
  };
  ips: BlockedIp[];
  reported: boolean;
  log_status?: "ok" | "denied" | "missing" | "agent_outdated" | "not_reporting";
  log_path?: string | null;
}

export interface SpamSource {
  domain: string | null;
  count: number;
  ips: { ip: string; ptr: string | null; count: number; firewall?: boolean }[];
  sender_domains: string[];
  senders?: { address: string; count: number; recipients?: string[] }[];
}

export interface Blocklist {
  revision: number;
  entries: {
    value: string;
    kind: "address" | "domain";
    by: string;
    at: string;
    reason: string | null;
  }[];
  agents: {
    name: string;
    applied: boolean;
    status: {
      revision: number;
      domains: string[];
      error: string | null;
      at: string;
    } | null;
  }[];
}

export interface SpamSources {
  period: MailPeriod;
  since: string;
  sources: SpamSource[];
  sender_domains: { domain: string; count: number }[];
}

export type WidgetType =
  | "kpis"
  | "storage"
  | "manual_backup"
  | "jobs"
  | "policies"
  | "mail_top"
  | "spam_sources"
  | "blocked_ips";

export interface Widget {
  id: string;
  type: WidgetType;
  size: "full" | "half";
  title?: string | null;
  options: Record<string, unknown>;
}

export interface AgentUpdate {
  published: { version: string; size: number } | null;
  auto: boolean;
  agents: {
    id: string;
    name: string;
    role: string;
    status: string;
    version: string | null;
    requested: boolean;
    last: {
      version: string;
      ok: boolean;
      error: string | null;
      at: string;
    } | null;
  }[];
}

/** A one-time enrolment token, shown once (create an agent, or enrol it again). */
export interface AgentToken {
  id: string;
  name: string;
  enrollment_token: string;
  enrollment_expires_at: string;
}

export interface StandbyAgent {
  id: string;
  name: string;
  hostname: string;
  role: "primary" | "standby";
  status: string;
  last_heartbeat_at: string | null;
}

export interface StandbyOverview {
  config: { enabled: boolean; interval_minutes: number };
  agents: StandbyAgent[];
  accounts: number;
  synced: number;
  partial: number;
  failed: number;
  never: number;
  behind: number;
  pending_jobs: number;
  oldest_waiting_at: string | null;
  lag_seconds: number;
  last_applied_at: string | null;
  problems: {
    email: string;
    status: string;
    error: string | null;
    applied_at: string | null;
  }[];
}

export interface FirewallBlock {
  id: string;
  network: string;
  reason: string | null;
  created_by: string | null;
  created_at: string;
  expires_at: string | null;
  expired: boolean;
  whitelisted: boolean;
}

export interface FirewallFeedSettings {
  include_suspended: boolean;
  exclude: string[];
  allowed_sources: string[];
  token_set: boolean;
  token_hint: string | null;
  token_created_at: string | null;
  last_fetch: {
    at: string;
    ip: string | null;
    family: string;
    count: number;
  } | null;
}

export interface Firewall {
  blocks: FirewallBlock[];
  settings: FirewallFeedSettings;
  whitelist: string[];
  counts: Record<string, number>;
  paths: Record<string, string>;
}

export interface ServerBackupRun {
  id: string;
  status: string;
  created_at: string;
  finished_at: string | null;
  error: string | null;
  file?: string | null;
  bytes?: number | null;
  sha256?: string | null;
  location?: string | null;
  manual: boolean;
}

export interface ServerBackup {
  enabled: boolean;
  schedule: string;
  timezone: string;
  keep: number;
  key_set: boolean;
  key_id: string | null;
  key_created_at: string | null;
  last: Record<string, unknown> | null;
  next_run: string | null;
  copy2: boolean;
  runs: ServerBackupRun[];
}

export interface RebuildStep {
  status: string;
  log: string[];
  error: string | null;
  started?: string;
  finished?: string;
}

export interface RebuildState {
  status: string;
  target?: { ip: string; hostname: string; username: string; port: number };
  steps?: Record<string, RebuildStep>;
  current?: string | null;
  error?: string | null;
  created_by?: string;
  created_at?: string;
  agent_name?: string;
  progress?: {
    total: number;
    done: number;
    failed: number;
    pending_jobs: number;
    remaining: number;
    agent_active: boolean;
  };
}

export interface RebuildInfo {
  state: RebuildState;
  defaults: {
    hostname: string | null;
    domains: string[];
    api_host: string | null;
    api_ip: string | null;
    packages: string[];
    agent_package: boolean;
    storage_ready: boolean;
    copy2: boolean;
    accounts: number;
  };
  steps: { id: string; label: string }[];
}

export interface RebuildCheck {
  fingerprint: string | null;
  key_type?: string | null;
  system: string;
  memory_gb: number;
  disk_gb: number;
  carbonio_installed: boolean;
  current_hostname: string;
  problems: string[];
}

export interface ContactsExport {
  domain_ids: string[];
  include_aliases: boolean;
  account_ids: string[];
  account_emails: string[];
  since: string | null;
  min_messages: number;
  exclude_internal: boolean;
  exclude_automated: boolean;
  category: string;
  encoding: "utf-8" | "windows-1252";
}

export interface AccountListPolicy {
  id: string;
  name: string;
  enabled: boolean;
  schedule: string;
  backup_type: string;
}

export interface AccountListInfo {
  id: string;
  name: string;
  description: string | null;
  count: number;
  created_by: string | null;
  created_at: string;
  policies: AccountListPolicy[];
}

export interface ListMembersResult {
  added: number;
  already: number;
  refused: number;
  unknown: string[];
  count: number;
}

export type OrgKind = "dg" | "dr" | "unit" | "antenna" | "other";

/** A structure of the organisation (menu Structures). */
export interface OrgContact {
  phone: string;
  fax: string;
  address: string;
  wilaya: string;
  website: string;
}

export interface OrgUnit {
  id: string;
  code: string;
  name: string;
  kind: OrgKind;
  parent_id: string | null;
  external_id: string | null;
  /** Phone, fax, address, wilaya, website (signatures); empty ones come from above. */
  contact?: Partial<OrgContact>;
  /** Names of the structures above it, from the top. */
  path: string[];
  direct: number;
  total: number;
  /** An antenna not under a unit yet (« à rattacher »). */
  needs_parent: boolean;
}

export interface OrgTree {
  units: OrgUnit[];
  unassigned: number;
  accounts: number;
}

export interface OrgImportResult {
  created: number;
  updated: number;
  errors: { line: number; message: string }[];
  tree: OrgTree;
}

export interface OrgAssignResult {
  assigned: number;
  already: number;
  refused: number;
  unknown: string[];
  count: number;
}

export interface SignatureTemplate {
  /** Empty for a template not saved yet. */
  id: string;
  name: string;
  html: string;
  /** https:// address or embedded data:image/…;base64,… */
  logo: string;
  logo_width: number;
  set_new: boolean;
  set_reply: boolean;
  keep_personal: boolean;
  max_length: number;
  /** What the server cleaned out of the HTML on save (scripts, event handlers…). */
  removed?: string[];
}

export interface SignatureRun {
  batch: string;
  op: "set" | "remove";
  at: string;
  by: string | null;
  name: string;
  total: number;
  too_long: number;
  pending: number;
  done: number;
  failed: number;
  kept: number;
  errors: { email: string; error: string }[];
}

export interface SignatureView {
  templates: SignatureTemplate[];
  fields: { key: string; label: string }[];
  last: SignatureRun | null;
}

export interface SignatureTarget {
  mode: "all" | "list" | "org" | "emails";
  list_id?: string | null;
  org_id?: string | null;
  emails?: string[];
}

export interface SignaturePreview {
  count: number;
  too_long: string[];
  unknown: string[];
  removed: string[];
  samples: { email: string; html: string; text: string; length: number }[];
}

export interface CarbonioUpgradeState {
  status: string;
  id?: string;
  target?: {
    ip: string;
    port: number;
    username?: string;
    agent_id: string | null;
    reboot: boolean;
    agent: boolean;
    custom: boolean;
    mailtest?: boolean;
    rollback?: boolean;
    test_mailbox?: string | null;
    external?: string | null;
    inbound?: boolean;
  };
  steps?: Record<string, RebuildStep>;
  current?: string | null;
  error?: string | null;
  created_by?: string;
  created_at?: string;
  finished_at?: string;
  hostname?: string;
  version_before?: string | null;
  version_after?: string | null;
  replication_paused?: boolean;
}

export interface CarbonioUpgradeInfo {
  state: CarbonioUpgradeState;
  steps: { id: string; label: string }[];
  agents: {
    id: string;
    name: string;
    /** Address the agent last called from: the server to connect to. */
    ip: string | null;
    hostname: string;
    role: string;
    version: string | null;
  }[];
  agent_package: string | null;
  custom: string[];
  stale_accounts: number;
  replication: boolean;
  /** Public key of CarboRewind for /root/.ssh/authorized_keys (root SSH without password). */
  ssh_public_key: string | null;
  /** Outside mailbox of the fallback SMTP server: the external mail tests. */
  external_address: string | null;
}

export interface CarbonioUpgradeCheck {
  fingerprint: string | null;
  key_type: string | null;
  hostname: string;
  version: string | null;
  packages: { name: string; from: string; to: string }[];
  carbonio_packages: number;
  free_gb: number;
  branding: boolean;
  agent_version: string | null;
  problems: string[];
}

/** ``/api/mailboxes``: the mailboxes of the structures an entity manager looks after. */
export interface MailboxOptions {
  everything: boolean;
  units: {
    id: string;
    code: string;
    name: string;
    kind: string;
    parent_id: string | null;
  }[];
  domains: { id: string; name: string }[];
  cos: string[];
  policies: {
    id: string;
    name: string;
    enabled: boolean;
    mode: string;
    older_than_days: number;
  }[];
  usual_quota_bytes: number | null;
  locales: string[];
}

export interface Mailbox {
  id: string;
  email: string;
  display_name: string | null;
  first_name: string | null;
  last_name: string | null;
  title: string | null;
  /** Carbonio profile: title, company, department, phone, mobile, street… */
  profile: Record<string, string>;
  status: "active" | "locked" | "closed" | "deleted";
  /** Asked from CarboRewind, not created in Carbonio yet. */
  creating: boolean;
  org_unit_id: string | null;
  org_unit: string | null;
  cos: string | null;
  quota_bytes: number | null;
  used_bytes: number | null;
  last_login_at: string | null;
  password_changed_at: string | null;
  password_expires_at: string | null;
  password_must_change: boolean;
  archive_policies: string[];
  archived_messages: number;
  archived_bytes: number;
  pending: { action: string; created_at: string }[];
}

export interface MailboxInput {
  local_part: string;
  domain_id: string;
  org_unit_id: string | null;
  first_name: string;
  last_name: string;
  display_name?: string | null;
  title?: string | null;
  company?: string | null;
  department?: string | null;
  employee_number?: string | null;
  phone?: string | null;
  mobile?: string | null;
  street?: string | null;
  postal_code?: string | null;
  city?: string | null;
  state?: string | null;
  country?: string | null;
  description?: string | null;
  notes?: string | null;
  password: string;
  must_change: boolean;
  cos?: string | null;
  quota_bytes?: number | null;
  locale?: string | null;
  hide_in_gal?: boolean;
  archive_policy_id?: string | null;
}

export interface MailboxRequest {
  id: string;
  action: "create" | "modify" | "password" | "quota";
  email: string;
  status: "pending" | "done" | "failed";
  error: string | null;
  value: number | null;
  created_at: string;
  done_at: string | null;
  created_by: string | null;
}

/** Changes of a mailbox: only the fields sent change; "" or null clears one. */
export type MailboxUpdate = Partial<
  Omit<
    MailboxInput,
    | "local_part"
    | "domain_id"
    | "password"
    | "must_change"
    | "quota_bytes"
    | "archive_policy_id"
    | "hide_in_gal"
  >
> & { hide_in_gal?: boolean | null };

export type DirectoryKind = "ad" | "carbonio";

export interface DirectorySettings {
  enabled: boolean;
  kind: DirectoryKind;
  url: string;
  start_tls: boolean;
  ca_pem: string;
  bind_dn: string;
  bind_password_set: boolean;
  user_base: string;
  user_filter: string;
  group_dn: string;
  default_filter: string;
  environment_ldap: boolean;
}

export interface DirectorySettingsIn {
  enabled: boolean;
  kind: DirectoryKind;
  url: string;
  start_tls: boolean;
  ca_pem: string;
  bind_dn: string;
  /** Omitted: keep the stored password. */
  bind_password?: string;
  user_base: string;
  user_filter: string;
  group_dn: string;
}

export interface DirectoryEntry {
  dn: string;
  login: string | null;
  upn: string | null;
  email: string | null;
  display_name: string | null;
  linked_user: string | null;
  linked_user_id: string | null;
}

export interface DirectoryTest {
  ok: boolean;
  error: string | null;
  found: Record<string, string | null> | null;
}
