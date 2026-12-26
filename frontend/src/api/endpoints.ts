import { downloadFile, request } from "./client";
import type {
  Analytics,
  AnalyticsDays,
  FeedItem,
  ServerCertificate,
  Mailbox,
  MailboxInput,
  MailboxUpdate,
  MailboxOptions,
  MailboxRequest,
  SignaturePreview,
  SignatureTarget,
  SignatureTemplate,
  SignatureView,
  AccountListInfo,
  AccountExportRequest,
  BulkRestoreRequest,
  BulkRestoreResult,
  OrgAssignResult,
  OrgContact,
  OrgImportResult,
  OrgKind,
  OrgTree,
  OrgUnit,
  ContactsExport,
  ListMembersResult,
  IpAction,
  LoginFilter,
  LoginSecurity,
  SpamSources,
  Blocklist,
  Widget,
  AccountGroup,
  PolicyRun,
  SavedView,
  ArchivedMailbox,
  CarbonioUpgradeCheck,
  CarbonioUpgradeInfo,
  CarbonioUpgradeState,
  RebuildCheck,
  RebuildInfo,
  RebuildState,
  RestoreTests,
  ServerBackup,
  ServerBackupRun,
  RestoreTestSettings,
  TelegramSettings,
  TelegramSettingsInput,
  BlacklistSettings,
  BlacklistStatus,
  MailQueueActionInput,
  MailQueueAgent,
  AgentTuning,
  AgentTuningInput,
  ArchivedMessage,
  ArchiveMode,
  ArchivePolicy,
  ArchivePolicyInput,
  ArchiveRun,
  ArchiveSearch,
  ArchiveSummary,
  LegalHold,
  OpenedMessage,
  AccountDetail,
  QuotaResult,
  StandbyOverview,
  AccountFacets,
  AccountItem,
  BulkBackupResult,
  AccountRow,
  AgentToken,
  AgentUpdate,
  BackupType,
  Dashboard,
  Domain,
  Health,
  ImportReport,
  Job,
  JobStatus,
  MailLimits,
  MonitoringOverview,
  MonitoringSettings,
  MailOverview,
  MailPeriod,
  Firewall,
  FirewallBlock,
  FirewallFeedSettings,
  MigrationBatch,
  MigrationBatchDetail,
  MigrationMailbox,
  MigrationOptions,
  MigrationRowInput,
  MigrationSource,
  MigrationSourceInput,
  NotificationSettings,
  NotificationSettingsInput,
  OutboxEntry,
  Page,
  Policy,
  PolicyInput,
  RestoreRequest,
  Role,
  SessionInfo,
  Snapshot,
  SnapshotFolder,
  SnapshotItem,
  StartResult,
  StorageSettings,
  StorageSettingsInput,
  StorageMaintenance,
  TotpSetup,
  TwoFactorPolicy,
  User,
  DirectoryEntry,
  DirectorySettings,
  DirectorySettingsIn,
  DirectoryTest,
} from "./types";

/** The template as the server takes it (no id, no list of removed elements). */
function signatureBody(
  t: SignatureTemplate,
): Omit<SignatureTemplate, "removed" | "id"> {
  return {
    name: t.name,
    html: t.html,
    logo: t.logo,
    logo_width: t.logo_width,
    set_new: t.set_new,
    set_reply: t.set_reply,
    keep_personal: t.keep_personal,
    max_length: t.max_length,
  };
}

export const api = {
  health: () => request<Health>("GET", "/healthz"),
  login: (username: string, password: string, otp?: string) =>
    request<SessionInfo>(
      "POST",
      "/api/auth/login",
      otp ? { username, password, otp } : { username, password },
    ),
  changePassword: (currentPassword: string, newPassword: string) =>
    request<undefined>("POST", "/api/auth/password", {
      current_password: currentPassword,
      new_password: newPassword,
    }),
  totpSetup: () => request<TotpSetup>("POST", "/api/auth/2fa/setup"),
  totpEnable: (code: string) =>
    request<{ recovery_codes: string[] }>("POST", "/api/auth/2fa/enable", {
      code,
    }),
  totpDisable: (code: string) =>
    request<undefined>("POST", "/api/auth/2fa/disable", { code }),
  totpRecoveryCodes: (code: string) =>
    request<{ recovery_codes: string[] }>(
      "POST",
      "/api/auth/2fa/recovery-codes",
      { code },
    ),
  users: () =>
    request<Page<User>>("GET", "/api/users", undefined, { limit: 200 }),
  createUser: (body: {
    username: string;
    auth_source: "local" | "ldap";
    password?: string | null;
    display_name?: string | null;
    email?: string | null;
  }) => request<User>("POST", "/api/users", body),
  updateUser: (
    id: string,
    body: {
      is_active?: boolean;
      display_name?: string | null;
      email?: string | null;
      unlock?: boolean;
      password?: string;
      reset_2fa?: boolean;
    },
  ) => request<User>("PATCH", `/api/users/${id}`, body),
  deleteUser: (id: string) => request<undefined>("DELETE", `/api/users/${id}`),
  grantRole: (
    id: string,
    role: Role,
    domainId: string | null,
    orgUnitId: string | null = null,
  ) =>
    request<User>("POST", `/api/users/${id}/roles`, {
      role,
      domain_id: domainId,
      org_unit_id: orgUnitId,
    }),
  revokeRole: (id: string, assignmentId: string) =>
    request<User>("DELETE", `/api/users/${id}/roles/${assignmentId}`),
  searchDirectory: (q: string) =>
    request<DirectoryEntry[]>("GET", "/api/users/directory/search", undefined, {
      q,
    }),
  linkDirectory: (id: string, login: string) =>
    request<User>("POST", `/api/users/${id}/directory`, { login }),
  unlinkDirectory: (id: string) =>
    request<User>("DELETE", `/api/users/${id}/directory`),
  mergeUser: (id: string, sourceId: string) =>
    request<User>("POST", `/api/users/${id}/merge`, { source_id: sourceId }),
  directorySettings: () =>
    request<DirectorySettings>("GET", "/api/settings/directory"),
  saveDirectorySettings: (body: DirectorySettingsIn) =>
    request<DirectorySettings>("PUT", "/api/settings/directory", body),
  testDirectory: (login: string) =>
    request<DirectoryTest>("POST", "/api/settings/directory/test", { login }),
  securityPolicy: () =>
    request<{ require_2fa: TwoFactorPolicy }>("GET", "/api/settings/security"),
  saveSecurityPolicy: (requireTwoFactor: TwoFactorPolicy) =>
    request<{ require_2fa: TwoFactorPolicy }>("PUT", "/api/settings/security", {
      require_2fa: requireTwoFactor,
    }),
  logout: () => request<undefined>("POST", "/api/auth/logout"),
  me: () => request<User>("GET", "/api/auth/me"),
  dashboard: () => request<Dashboard>("GET", "/api/dashboard"),
  analytics: (days: AnalyticsDays, orgUnitId?: string | null) =>
    request<Analytics>("GET", "/api/dashboard/analytics", undefined, {
      days,
      ...(orgUnitId ? { org_unit_id: orgUnitId } : {}),
    }),
  notificationFeed: () =>
    request<{ items: FeedItem[] }>(
      "GET",
      "/api/notifications/feed",
      undefined,
      { limit: 100 }, // grouped on screen
    ),
  domains: () =>
    request<Page<Domain>>("GET", "/api/domains", undefined, { limit: 200 }),
  accounts: (domainId: string, q?: string, offset = 0) =>
    request<Page<AccountRow>>(
      "GET",
      `/api/domains/${domainId}/accounts`,
      undefined,
      {
        q,
        limit: 50,
        offset,
      },
    ),
  accountList: (params: {
    q?: string;
    filters: string[];
    sort: string;
    order: "asc" | "desc";
    limit: number;
    offset: number;
  }) =>
    request<Page<AccountItem>>("GET", "/api/accounts", undefined, {
      q: params.q,
      f: params.filters,
      sort: params.sort,
      order: params.order,
      limit: params.limit,
      offset: params.offset,
    }),
  accountFacets: () => request<AccountFacets>("GET", "/api/accounts/facets"),
  accountGroups: (params: { groupBy: string; q?: string; filters: string[] }) =>
    request<AccountGroup[]>("GET", "/api/accounts/groups", undefined, {
      group_by: params.groupBy,
      q: params.q,
      f: params.filters,
    }),
  views: (page: string) =>
    request<SavedView[]>("GET", "/api/views", undefined, { page }),
  saveView: (body: {
    page: string;
    name: string;
    query: string;
    shared: boolean;
  }) => request<SavedView>("POST", "/api/views", body),
  deleteView: (id: string) => request<undefined>("DELETE", `/api/views/${id}`),
  policyRuns: (id: string, offset = 0) =>
    request<Page<PolicyRun>>("GET", `/api/policies/${id}/runs`, undefined, {
      limit: 20,
      offset,
    }),
  bulkRestore: (body: BulkRestoreRequest) =>
    request<BulkRestoreResult>("POST", "/api/restores/bulk", body),
  exportAccounts: (body: AccountExportRequest) =>
    downloadFile("/api/accounts/export", body),
  bulkBackup: (accountIds: string[], backupType: BackupType) =>
    request<BulkBackupResult>("POST", "/api/backups/bulk", {
      account_ids: accountIds,
      backup_type: backupType,
    }),
  standby: () => request<StandbyOverview>("GET", "/api/standby"),
  saveStandby: (enabled: boolean, intervalMinutes: number) =>
    request<{ enabled: boolean; interval_minutes: number }>(
      "PUT",
      "/api/standby/settings",
      { enabled, interval_minutes: intervalMinutes },
    ),
  setAgentRole: (agentId: string, role: "primary" | "standby") =>
    request<{ id: string; role: string }>(
      "PUT",
      `/api/standby/agents/${agentId}/role`,
      { role },
    ),
  createAgent: (body: {
    name: string;
    hostname: string;
    role: "primary" | "standby";
  }) => request<AgentToken>("POST", "/api/agents", body),
  agentUpdate: () => request<AgentUpdate>("GET", "/api/agents/update"),
  saveAgentUpdate: (auto: boolean) =>
    request<AgentUpdate>("PUT", "/api/agents/update", { auto }),
  requestAgentUpgrade: (agentId: string) =>
    request<AgentUpdate>("POST", `/api/agents/${agentId}/upgrade`),
  reissueAgentToken: (agentId: string) =>
    request<AgentToken>("POST", `/api/agents/${agentId}/token`),
  revokeAgent: (agentId: string) =>
    request<unknown>("POST", `/api/agents/${agentId}/revoke`),
  standbySyncNow: () =>
    request<{ queued: number }>("POST", "/api/standby/sync-now"),
  promoteStandby: (agentId: string, confirm: string) =>
    request<{ promoted: string; demoted: string[] }>(
      "POST",
      "/api/standby/promote",
      { agent_id: agentId, confirm },
    ),
  setQuota: (accountIds: string[], quotaBytes: number, reason?: string) =>
    request<QuotaResult>("POST", "/api/mail/accounts/quota", {
      account_ids: accountIds,
      quota_bytes: quotaBytes,
      reason: reason || null,
    }),
  account: (id: string) => request<AccountDetail>("GET", `/api/accounts/${id}`),
  snapshots: (id: string) =>
    request<Page<Snapshot>>("GET", `/api/accounts/${id}/snapshots`, undefined, {
      limit: 100,
    }),
  jobs: (
    filters: {
      status?: JobStatus;
      account_id?: string;
      kind?: string;
      q?: string;
      hours?: number;
      unresolved?: boolean;
      sort?: string;
      order?: "asc" | "desc";
      limit?: number;
      offset?: number;
    } = {},
  ) =>
    request<Page<Job>>("GET", "/api/jobs", undefined, {
      limit: 50,
      ...filters,
    }),
  job: (id: string) => request<Job>("GET", `/api/jobs/${id}`),
  snapshotFolders: (accountId: string, snapshotId: string) =>
    request<SnapshotFolder[]>(
      "GET",
      `/api/accounts/${accountId}/snapshots/${snapshotId}/folders`,
    ),
  snapshotItems: (
    accountId: string,
    snapshotId: string,
    filters: { folder_id?: number; q?: string; offset?: number } = {},
  ) =>
    request<Page<SnapshotItem>>(
      "GET",
      `/api/accounts/${accountId}/snapshots/${snapshotId}/items`,
      undefined,
      { limit: 50, ...filters },
    ),
  startRestore: (body: RestoreRequest) =>
    request<Job>("POST", "/api/restores", body),
  policies: () => request<Policy[]>("GET", "/api/policies"),
  createPolicy: (body: PolicyInput) =>
    request<Policy>("POST", "/api/policies", body),
  updatePolicy: (id: string, body: Partial<PolicyInput>) =>
    request<Policy>("PATCH", `/api/policies/${id}`, body),
  deletePolicy: (id: string) =>
    request<undefined>("DELETE", `/api/policies/${id}`),
  notificationSettings: () =>
    request<NotificationSettings>("GET", "/api/settings/notifications"),
  saveNotificationSettings: (body: NotificationSettingsInput) =>
    request<NotificationSettings>("PUT", "/api/settings/notifications", body),
  testNotification: (to?: string, server: "main" | "fallback" = "main") =>
    request<{ ok: boolean; error: string | null }>(
      "POST",
      "/api/settings/notifications/test",
      to ? { to, server } : { server },
    ),
  notificationOutbox: () =>
    request<OutboxEntry[]>("GET", "/api/settings/notifications/outbox"),
  migrationSources: () =>
    request<MigrationSource[]>("GET", "/api/migrations/sources"),
  createMigrationSource: (body: MigrationSourceInput) =>
    request<MigrationSource>("POST", "/api/migrations/sources", body),
  updateMigrationSource: (id: string, body: MigrationSourceInput) =>
    request<MigrationSource>("PUT", `/api/migrations/sources/${id}`, body),
  deleteMigrationSource: (id: string) =>
    request<undefined>("DELETE", `/api/migrations/sources/${id}`),
  migrationBatches: () =>
    request<MigrationBatch[]>("GET", "/api/migrations/batches"),
  migrationBatch: (id: string) =>
    request<MigrationBatchDetail>("GET", `/api/migrations/batches/${id}`),
  saveMigrationBatch: (
    id: string | null,
    body: { name: string; source_id: string; options: MigrationOptions },
  ) =>
    id
      ? request<MigrationBatch>("PUT", `/api/migrations/batches/${id}`, body)
      : request<MigrationBatch>("POST", "/api/migrations/batches", body),
  setAutoSync: (id: string, minutes: number | null) =>
    request<MigrationBatch>("PUT", `/api/migrations/batches/${id}/auto-sync`, {
      minutes,
    }),
  deleteMigrationBatch: (id: string) =>
    request<undefined>("DELETE", `/api/migrations/batches/${id}`),
  importMigrationFile: (id: string, file: Blob, targetDomain?: string) =>
    request<ImportReport>(
      "POST",
      `/api/migrations/batches/${id}/import`,
      file,
      { target_domain: targetDomain },
    ),
  addMigrationMailboxes: (
    id: string,
    rows: MigrationRowInput[],
    targetDomain?: string,
  ) =>
    request<ImportReport>("POST", `/api/migrations/batches/${id}/mailboxes`, {
      rows,
      target_domain: targetDomain || null,
    }),
  rematchMigration: (id: string, targetDomain?: string, all = false) =>
    request<ImportReport>("POST", `/api/migrations/batches/${id}/match`, {
      target_domain: targetDomain || null,
      all,
    }),
  updateMigrationMailbox: (
    id: string,
    body: {
      target_email?: string | null;
      clear_target?: boolean;
      source_login?: string | null;
      password?: string | null;
      root?: string | null;
    },
  ) =>
    request<MigrationMailbox>("PATCH", `/api/migrations/mailboxes/${id}`, body),
  moveMigrationMailboxes: (mailboxIds: string[], batchId: string) =>
    request<{ moved: number; skipped: { source: string; reason: string }[] }>(
      "POST",
      "/api/migrations/mailboxes/move",
      { mailbox_ids: mailboxIds, batch_id: batchId },
    ),
  deleteMigrationMailbox: (id: string) =>
    request<undefined>("DELETE", `/api/migrations/mailboxes/${id}`),
  startMigration: (id: string, mailboxIds: string[] | null, dryRun: boolean) =>
    request<StartResult>("POST", `/api/migrations/batches/${id}/start`, {
      mailbox_ids: mailboxIds,
      dry_run: dryRun,
    }),
  cancelMigration: (id: string) =>
    request<{ cancelled: number }>(
      "POST",
      `/api/migrations/batches/${id}/cancel`,
    ),
  forgetMigrationPasswords: (id: string) =>
    request<undefined>(
      "POST",
      `/api/migrations/batches/${id}/forget-passwords`,
    ),
  archivePolicies: () =>
    request<ArchivePolicy[]>("GET", "/api/archives/policies"),
  createArchivePolicy: (body: ArchivePolicyInput) =>
    request<ArchivePolicy>("POST", "/api/archives/policies", body),
  updateArchivePolicy: (id: string, body: Partial<ArchivePolicyInput>) =>
    request<ArchivePolicy>("PATCH", `/api/archives/policies/${id}`, body),
  deleteArchivePolicy: (id: string) =>
    request<undefined>("DELETE", `/api/archives/policies/${id}`),
  runArchivePolicy: (id: string, simulate: boolean) =>
    request<{ run: string; mode: ArchiveMode; jobs: number }>(
      "POST",
      `/api/archives/policies/${id}/run`,
      { simulate },
    ),
  archiveRuns: (policyId?: string, limit = 50) =>
    request<Page<ArchiveRun>>("GET", "/api/archives/runs", undefined, {
      policy_id: policyId,
      limit,
    }),
  archiveSummary: () => request<ArchiveSummary>("GET", "/api/archives/summary"),
  archivedMessages: (search: ArchiveSearch) =>
    request<Page<ArchivedMessage>>("GET", "/api/archives/messages", undefined, {
      ...search,
    }),
  openArchivedMessage: (id: number) =>
    request<{ job_id: string }>("POST", `/api/archives/messages/${id}/open`),
  openedMessage: (jobId: string) =>
    request<OpenedMessage>("GET", `/api/archives/open/${jobId}`),
  emlUrl: (jobId: string) => `/api/archives/open/${jobId}/eml`,
  restoreArchived: (
    ids: number[],
    mode: "new_folder" | "original",
    targetAccountId?: string,
  ) =>
    request<Job[]>("POST", "/api/archives/restore", {
      ids,
      mode,
      target_account_id: targetAccountId,
    }),
  archivedMailboxes: (q: string, offset = 0) =>
    request<Page<ArchivedMailbox>>(
      "GET",
      "/api/archives/mailboxes",
      undefined,
      {
        q: q || undefined,
        offset,
        limit: 50,
      },
    ),
  restoreArchivedMailbox: (
    accountId: string,
    body: {
      mode: "original" | "new_folder";
      only_removed: boolean;
      target_account_id?: string;
    },
  ) =>
    request<Job[]>("POST", `/api/archives/accounts/${accountId}/restore`, body),
  legalHolds: () => request<LegalHold[]>("GET", "/api/archives/legal-holds"),
  startLegalHold: (
    accountId: string,
    note: string,
    options: {
      remove_from_mailbox?: boolean;
      older_than_days?: number;
      confirm?: string;
    } = {},
  ) =>
    request<Job>("POST", `/api/archives/accounts/${accountId}/legal-hold`, {
      note,
      ...options,
    }),
  deleteMailbox: (accountId: string, confirm: string, reason?: string) =>
    request<{ id: string | null; action: string; queued: boolean }>(
      "POST",
      `/api/mail/accounts/${accountId}/delete`,
      { confirm, reason: reason || null },
    ),
  releaseLegalHold: (accountId: string) =>
    request<undefined>(
      "DELETE",
      `/api/archives/accounts/${accountId}/legal-hold`,
    ),
  mailLimits: () => request<MailLimits>("GET", "/api/mail/limits"),
  agentTuning: () => request<AgentTuning>("GET", "/api/settings/agent"),
  saveAgentTuning: (body: AgentTuningInput) =>
    request<AgentTuning>("PUT", "/api/settings/agent", body),
  blacklist: () => request<BlacklistStatus>("GET", "/api/monitoring/blacklist"),
  saveBlacklist: (body: BlacklistSettings) =>
    request<BlacklistStatus>("PUT", "/api/monitoring/blacklist", body),
  checkBlacklist: () =>
    request<BlacklistStatus>("POST", "/api/monitoring/blacklist/check"),
  mailQueue: () => request<MailQueueAgent[]>("GET", "/api/monitoring/queue"),
  mailTest: (agent_id: string) =>
    request<{ id: string }>("POST", "/api/monitoring/mail-test", { agent_id }),
  serverCertificate: () =>
    request<ServerCertificate>("GET", "/api/monitoring/server-certificate"),
  renewServerCertificate: (force: boolean) =>
    request<{ at: string }>(
      "POST",
      "/api/monitoring/server-certificate/renew",
      {
        force,
      },
    ),
  certRenew: (agent_id: string, dry_run = false) =>
    request<{ id: string }>("POST", "/api/monitoring/cert-renew", {
      agent_id,
      dry_run,
    }),
  pauseAutostart: (minutes: number) =>
    request<{ paused_until: string | null }>(
      "POST",
      "/api/monitoring/autostart/pause",
      { minutes },
    ),
  mailQueueAction: (body: MailQueueActionInput) =>
    request<{ id: string }>("POST", "/api/monitoring/queue/actions", body),
  telegram: () => request<TelegramSettings>("GET", "/api/settings/telegram"),
  saveTelegram: (body: TelegramSettingsInput) =>
    request<TelegramSettings>("PUT", "/api/settings/telegram", body),
  testTelegram: () =>
    request<{ ok: boolean; error: string | null }>(
      "POST",
      "/api/settings/telegram/test",
    ),
  telegramChats: () =>
    request<{ id: string; title: string; type: string }[]>(
      "GET",
      "/api/settings/telegram/chats",
    ),
  carbonioUpgrade: () =>
    request<CarbonioUpgradeInfo>("GET", "/api/carbonio-upgrade"),
  carbonioUpgradeCheck: (body: {
    agent_id: string;
    port: number;
    username: string;
    password: string;
  }) =>
    request<CarbonioUpgradeCheck>("POST", "/api/carbonio-upgrade/check", body),
  carbonioUpgradeStart: (body: {
    agent_id: string;
    port: number;
    username: string;
    password: string;
    fingerprint: string;
    reboot: boolean;
    agent: boolean;
    custom: boolean;
    snapshot_taken: boolean;
    mailtest: boolean;
    rollback: boolean;
    test_mailbox: string;
  }) =>
    request<{ state: CarbonioUpgradeState }>(
      "POST",
      "/api/carbonio-upgrade/start",
      body,
    ),
  carbonioUpgradeResume: (password: string) =>
    request<{ state: CarbonioUpgradeState }>(
      "POST",
      "/api/carbonio-upgrade/resume",
      { password },
    ),
  carbonioUpgradeCancel: () =>
    request<{ state: CarbonioUpgradeState }>(
      "POST",
      "/api/carbonio-upgrade/cancel",
    ),
  carbonioUpgradeFinish: () =>
    request<{ state: CarbonioUpgradeState }>(
      "POST",
      "/api/carbonio-upgrade/finish",
    ),
  rebuild: () => request<RebuildInfo>("GET", "/api/rebuild"),
  rebuildCheck: (body: {
    ip: string;
    port: number;
    username: string;
    password: string;
  }) => request<RebuildCheck>("POST", "/api/rebuild/check", body),
  rebuildStart: (body: {
    ip: string;
    port: number;
    username: string;
    password: string;
    hostname: string;
    api_ip: string | null;
    fingerprint: string;
    repository_key: string;
    packages: string[];
  }) => request<{ state: RebuildState }>("POST", "/api/rebuild/start", body),
  rebuildResume: (password: string, repositoryKey: string | null) =>
    request<{ state: RebuildState }>("POST", "/api/rebuild/resume", {
      password,
      repository_key: repositoryKey,
    }),
  rebuildCancel: () =>
    request<{ state: RebuildState }>("POST", "/api/rebuild/cancel"),
  rebuildFinish: () =>
    request<{ state: RebuildState }>("POST", "/api/rebuild/finish"),
  lists: () => request<AccountListInfo[]>("GET", "/api/lists"),
  createList: (name: string, description?: string) =>
    request<AccountListInfo>("POST", "/api/lists", {
      name,
      description: description || null,
    }),
  updateList: (id: string, body: { name?: string; description?: string }) =>
    request<AccountListInfo>("PATCH", `/api/lists/${id}`, body),
  deleteList: (id: string) => request<undefined>("DELETE", `/api/lists/${id}`),
  addListMembers: (
    id: string,
    body: {
      account_ids?: string[];
      emails?: string[];
      q?: string | null;
      filters?: string[] | null;
    },
  ) => request<ListMembersResult>("POST", `/api/lists/${id}/members`, body),
  removeListMembers: (
    id: string,
    body: { account_ids?: string[]; all?: boolean },
  ) =>
    request<ListMembersResult>("POST", `/api/lists/${id}/members/remove`, body),
  signatures: () => request<SignatureView>("GET", "/api/signatures"),
  createSignatureTemplate: (body: SignatureTemplate) =>
    request<SignatureTemplate>(
      "POST",
      "/api/signatures/templates",
      signatureBody(body),
    ),
  saveSignatureTemplate: (body: SignatureTemplate) =>
    request<SignatureTemplate>(
      "PUT",
      `/api/signatures/templates/${body.id}`,
      signatureBody(body),
    ),
  deleteSignatureTemplate: (id: string) =>
    request<undefined>("DELETE", `/api/signatures/templates/${id}`),
  previewSignature: (
    template: SignatureTemplate,
    target: SignatureTarget,
    email?: string,
  ) => {
    const tpl = signatureBody(template);
    return request<SignaturePreview>("POST", "/api/signatures/preview", {
      template: tpl,
      target,
      email: email || null,
    });
  },
  applySignature: (
    templateId: string,
    target: SignatureTarget,
    op: "set" | "remove",
    expected: number,
  ) =>
    request<{ queued: number; too_long: number; batch: string }>(
      "POST",
      "/api/signatures/apply",
      { template_id: templateId, target, op, expected },
    ),
  orgUnits: () => request<OrgTree>("GET", "/api/org-units"),
  mailboxOptions: () =>
    request<MailboxOptions>("GET", "/api/mailboxes/options"),
  mailboxes: (params: {
    q?: string;
    unit_id?: string;
    limit?: number;
    offset?: number;
  }) =>
    request<Page<Mailbox>>("GET", "/api/mailboxes", undefined, {
      q: params.q || undefined,
      unit_id: params.unit_id || undefined,
      limit: params.limit ?? 50,
      offset: params.offset ?? 0,
    }),
  createMailbox: (body: MailboxInput) =>
    request<{ id: string; email: string; action_id: string }>(
      "POST",
      "/api/mailboxes",
      body,
    ),
  mailboxPassword: (id: string, password: string, mustChange: boolean) =>
    request<{ id: string | null; action: string; queued: boolean }>(
      "POST",
      `/api/mailboxes/${id}/password`,
      { password, must_change: mustChange },
    ),
  mailboxQuota: (id: string, quotaBytes: number, reason?: string) =>
    request<{ id: string | null; action: string; queued: boolean }>(
      "POST",
      `/api/mailboxes/${id}/quota`,
      { quota_bytes: quotaBytes, reason: reason || null },
    ),
  mailboxArchiving: (id: string, policyId: string, include: boolean) =>
    request<{ archive_policies: string[] }>(
      "POST",
      `/api/mailboxes/${id}/archiving`,
      { policy_id: policyId, include },
    ),
  mailbox: (id: string) => request<Mailbox>("GET", `/api/mailboxes/${id}`),
  updateMailbox: (id: string, body: MailboxUpdate) =>
    request<{ id: string | null; action: string; queued: boolean }>(
      "PATCH",
      `/api/mailboxes/${id}`,
      body,
    ),
  mailboxRequests: () =>
    request<MailboxRequest[]>("GET", "/api/mailboxes/requests"),
  createOrgUnit: (body: {
    code: string;
    name: string;
    kind?: OrgKind | null;
    parent_id?: string | null;
  }) => request<OrgUnit>("POST", "/api/org-units", body),
  updateOrgUnit: (
    id: string,
    body: {
      code?: string;
      name?: string;
      kind?: OrgKind;
      parent_id?: string | null;
      external_id?: string;
      contact?: OrgContact;
    },
  ) => request<OrgUnit>("PATCH", `/api/org-units/${id}`, body),
  deleteOrgUnit: (id: string) =>
    request<undefined>("DELETE", `/api/org-units/${id}`),
  importOrgUnits: (file: Blob) =>
    request<OrgImportResult>("POST", "/api/org-units/import", file),
  assignOrgUnit: (
    id: string,
    body: {
      account_ids?: string[];
      emails?: string[];
      q?: string | null;
      filters?: string[] | null;
    },
  ) => request<OrgAssignResult>("POST", `/api/org-units/${id}/accounts`, body),
  unassignOrgUnit: (body: {
    account_ids?: string[];
    q?: string | null;
    filters?: string[] | null;
  }) => request<OrgAssignResult>("POST", "/api/org-units/unassign", body),
  exportContacts: (body: ContactsExport) =>
    downloadFile("/api/contacts/export", body),
  serverBackup: () => request<ServerBackup>("GET", "/api/server-backup"),
  saveServerBackup: (body: {
    enabled: boolean;
    schedule: string;
    timezone: string;
    keep: number;
  }) => request<ServerBackup>("PUT", "/api/server-backup", body),
  serverBackupKey: () =>
    request<{ private_key: string; key_id: string }>(
      "POST",
      "/api/server-backup/key",
    ),
  runServerBackup: () =>
    request<ServerBackupRun>("POST", "/api/server-backup/run"),
  restoreTests: () =>
    request<RestoreTests>("GET", "/api/monitoring/restore-tests"),
  saveRestoreTests: (body: RestoreTestSettings) =>
    request<RestoreTests>("PUT", "/api/monitoring/restore-tests", body),
  runRestoreTest: () =>
    request<RestoreTests>("POST", "/api/monitoring/restore-tests/run"),
  serverLog: (process: "api" | "scheduler", lines: number) =>
    request<{
      process: string;
      available: boolean;
      lines: Record<string, unknown>[];
    }>("GET", "/api/logs/server", undefined, { process, lines }),
  askAgentLog: (source: "agent" | "mail" | "mailbox", lines: number) =>
    request<{ job_id: string }>("POST", "/api/logs/agent", { source, lines }),
  agentLog: (jobId: string) =>
    request<{ status: JobStatus; error: string | null; text: string | null }>(
      "GET",
      `/api/logs/agent/${jobId}`,
    ),
  monitoring: () =>
    request<MonitoringOverview>("GET", "/api/monitoring/overview"),
  saveMonitoringSettings: (body: MonitoringSettings) =>
    request<MonitoringSettings>("PUT", "/api/monitoring/settings", body),
  verifyNow: (target: "primary" | "replica", sample: number) =>
    request<{ queued: boolean; job_id: string | null }>(
      "POST",
      "/api/monitoring/verify",
      { target, sample },
    ),
  mailSecurity: (period: MailPeriod, onlyBlocked = false, limit = 100) =>
    request<LoginSecurity>("GET", "/api/mail/security", undefined, {
      period,
      only_blocked: onlyBlocked ? "true" : undefined,
      limit,
    }),
  loginFilter: () => request<LoginFilter>("GET", "/api/mail/login-filter"),
  firewall: () => request<Firewall>("GET", "/api/firewall"),
  firewallBlock: (ip: string, reason?: string) =>
    request<FirewallBlock>("POST", "/api/firewall/blocks", {
      ip,
      reason: reason || null,
    }),
  firewallUnblock: (ip: string) =>
    request<undefined>("POST", "/api/firewall/blocks/remove", { ip }),
  firewallSettings: (body: {
    include_suspended: boolean;
    exclude: string[];
    allowed_sources: string[];
  }) => request<FirewallFeedSettings>("PUT", "/api/firewall/settings", body),
  firewallToken: () =>
    request<{ token: string }>("POST", "/api/firewall/token"),
  firewallRevoke: () => request<undefined>("DELETE", "/api/firewall/token"),
  ipAction: (action: "trust" | "untrust", ip: string, restartMailbox = false) =>
    request<IpAction>("POST", `/api/mail/login-filter/${action}`, {
      ip,
      restart_mailbox: restartMailbox,
    }),
  blocklist: () => request<Blocklist>("GET", "/api/mail/blocklist"),
  blockSender: (value: string, reason?: string, force = false) =>
    request<Blocklist>("POST", "/api/mail/blocklist", {
      value,
      reason: reason || null,
      force,
    }),
  unblockSender: (value: string) =>
    request<Blocklist>("POST", "/api/mail/blocklist/remove", { value }),
  trustlist: () => request<Blocklist>("GET", "/api/mail/trustlist"),
  trustSender: (value: string, reason?: string, force = false) =>
    request<Blocklist>("POST", "/api/mail/trustlist", {
      value,
      reason: reason || null,
      force,
    }),
  untrustSender: (value: string) =>
    request<Blocklist>("POST", "/api/mail/trustlist/remove", { value }),
  spamSources: (period: MailPeriod) =>
    request<SpamSources>("GET", "/api/mail/spam-sources", undefined, {
      period,
    }),
  dashboardLayout: () =>
    request<{ widgets: Widget[] | null }>("GET", "/api/me/dashboard"),
  saveDashboardLayout: (widgets: Widget[] | null) =>
    request<{ widgets: Widget[] | null }>("PUT", "/api/me/dashboard", {
      widgets,
    }),
  mailOverview: (period: MailPeriod) =>
    request<MailOverview>("GET", "/api/mail/overview", undefined, { period }),
  saveMailLimits: (body: MailLimits) =>
    request<MailLimits>("PUT", "/api/mail/limits", body),
  ackMailAlert: (id: string) =>
    request<undefined>("POST", `/api/mail/alerts/${id}/ack`),
  accountLock: (
    accountId: string,
    action: "lock" | "unlock" | "close",
    reason?: string,
  ) =>
    request<{ id: string | null; action: string; queued: boolean }>(
      "POST",
      `/api/mail/accounts/${accountId}/${action}`,
      { reason: reason ?? null },
    ),
  resetPassword: (accountId: string, password: string, mustChange: boolean) =>
    request<{ id: string | null; action: string; queued: boolean }>(
      "POST",
      `/api/mail/accounts/${accountId}/password`,
      { password, must_change: mustChange },
    ),
  storageSettings: () =>
    request<StorageSettings>("GET", "/api/settings/storage"),
  saveStorageSettings: (body: StorageSettingsInput) =>
    request<StorageSettings>("PUT", "/api/settings/storage", body),
  storageMaintenance: () =>
    request<StorageMaintenance>("GET", "/api/settings/storage/maintenance"),
  saveStorageMaintenance: (body: StorageMaintenance) =>
    request<StorageMaintenance>("PUT", "/api/settings/storage/maintenance", {
      windows: body.windows,
      timezone: body.timezone,
      paused_until: body.paused_until,
    }),
  replicateNow: () =>
    request<{ job_id: string }>("POST", "/api/settings/storage/replicate"),
  backupAll: (backupType: BackupType, domainId?: string) =>
    request<BulkBackupResult>("POST", "/api/backups/all", {
      backup_type: backupType,
      domain_id: domainId || null,
    }),
  runPolicy: (id: string) =>
    request<BulkBackupResult>("POST", `/api/policies/${id}/run`, {}),
  startBackup: (accountId: string, backupType: BackupType) =>
    request<Job>("POST", "/api/backups", {
      account_id: accountId,
      backup_type: backupType,
    }),
};
