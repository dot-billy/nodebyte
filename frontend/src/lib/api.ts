// API calls go to the same origin — Next.js rewrites /api/* to the backend.
// This keeps cookies same-origin so refresh tokens survive page reloads.
const BASE = "";

export class ApiError extends Error {
  constructor(public status: number, public body: Record<string, unknown>) {
    super(body.detail as string ?? `API error ${status}`);
  }
}

let accessToken: string | null = null;
let refreshRequest: Promise<TokenResponse> | null = null;

export function setAccessToken(token: string | null) {
  accessToken = token;
}

export function getAccessToken() {
  return accessToken;
}

export async function request<T>(path: string, init: RequestInit = {}): Promise<T> {
  const headers: Record<string, string> = {
    "Content-Type": "application/json",
    ...(init.headers as Record<string, string> ?? {}),
  };

  if (accessToken) {
    headers["Authorization"] = `Bearer ${accessToken}`;
  }

  const res = await fetch(`${BASE}${path}`, {
    ...init,
    headers,
    credentials: "include",
  });

  if (res.status === 204) return undefined as T;

  const body = await res.json();

  if (!res.ok) throw new ApiError(res.status, body);

  return body as T;
}

export interface TokenResponse {
  access_token: string;
  token_type: string;
}

export interface ApiTokenPublic {
  id: string;
  name: string;
  token_prefix: string;
  created_at: string;
  expires_at: string | null;
  last_used_at: string | null;
  revoked_at: string | null;
  is_active: boolean;
}

export interface ApiTokenCreated extends ApiTokenPublic {
  token: string;
}

export interface UserPublic {
  id: string;
  email: string;
  full_name: string | null;
  is_superuser: boolean;
  created_at: string;
}

export interface TeamPublic {
  id: string;
  name: string;
  slug: string;
  created_at: string;
  my_role: string | null;
}

export interface MemberPublic {
  id: string;
  user_id: string;
  email: string;
  full_name: string | null;
  role: string;
  joined_at: string;
}

export interface InvitePublic {
  id: string;
  team_id: string;
  invited_email: string;
  role: string;
  token_prefix: string;
  invited_by_email: string | null;
  created_at: string;
  expires_at: string;
}

export interface InviteCreated extends InvitePublic {
  token: string;
}

export interface InviteInfo {
  team_name: string;
  team_slug: string;
  invited_email: string;
  role: string;
  invited_by_email: string | null;
  expires_at: string;
  expired: boolean;
  already_accepted: boolean;
}

export interface RegistrationTokenPublic {
  id: string;
  team_id: string;
  label: string;
  token_prefix: string;
  created_by_email: string | null;
  max_uses: number | null;
  use_count: number;
  allowed_kinds: string[] | null;
  expires_at: string | null;
  last_used_at: string | null;
  is_active: boolean;
  is_usable: boolean;
  created_at: string;
}

export interface RegistrationTokenCreated extends RegistrationTokenPublic {
  token: string;
}

export interface NodePublic {
  summary: string | null;
  source_name: string | null;
  document_created_at: string | null;
  document_updated_at: string | null;
  id: string;
  team_id: string;
  parent_node_id: string | null;
  inventory_source_id: string | null;
  external_id: string | null;
  kind: string;
  name: string;
  hostname: string | null;
  ip: string | null;
  url: string | null;
  tags: string[];
  meta: Record<string, unknown>;
  notes: string | null;
  last_seen_at: string | null;
  last_seen_source: string | null;
  lifecycle_status: "active" | "ignored" | "retired";
  reviewed_at: string | null;
  reviewed_by_id: string | null;
  reviewed_by_email: string | null;
  owner_user_id: string | null;
  owner_email: string | null;
  created_at: string;
  updated_at: string;
}

export interface TagCount {
  tag: string;
  count: number;
}

export interface CollectionPublic {
  id: string;
  team_id: string;
  name: string;
  description: string | null;
  resource_count: number;
  created_at: string;
  updated_at: string;
}

export interface NodeListParams {
  q?: string; scope?: "inventory" | "knowledge"; collection_id?: string;
  parent_id?: string; limit?: number; offset?: number; kind?: string[];
  has_url?: boolean; tags?: string[]; is_orphan?: boolean;
  lifecycle_status?: string[]; stale_after_days?: number;
}

export interface BrowseNode extends NodePublic {
  child_count: number;
  parent_name: string | null;
}

export interface ParentOptions {
  nodes: NodePublic[];
  total: number;
  next_offset: number | null;
}

export interface NodeBrowsePage extends Omit<ParentOptions, "nodes"> {
  nodes: BrowseNode[];
  page_total: number;
  facets: {
    kinds: { value: string; count: number }[];
    tags: { value: string; count: number }[];
  };
}

export interface NodeLastSeenStats {
  last_24h: number;
  last_7d: number;
  last_30d: number;
  never: number;
}

export interface NodeStats {
  total: number;
  by_kind: Record<string, number>;
  last_seen: NodeLastSeenStats;
  top_tags: TagCount[];
  ip_segments: { segment: string; node_count: number; address_count: number }[];
  ip_family_nodes: Record<string, number>;
}

export interface StaleReviewSummary {
  stale_after_days: number;
  pending: number;
  ignored: number;
  retired: number;
  total_stale: number;
}

export interface StaleReviewQueue {
  summary: StaleReviewSummary;
  nodes: NodePublic[];
}

export interface AuditEventPublic {
  id: string;
  team_id: string | null;
  actor_user_id: string | null;
  actor_type: "user" | "automation" | "system";
  actor_label: string | null;
  action: string;
  resource_type: string;
  resource_id: string | null;
  resource_name: string | null;
  before_data: Record<string, unknown> | null;
  after_data: Record<string, unknown> | null;
  context: Record<string, unknown>;
  inventory_source_id: string | null;
  sync_run_id: string | null;
  created_at: string;
}

export interface AuditEventPage {
  total: number;
  events: AuditEventPublic[];
}

export interface InventorySourcePublic {
  id: string;
  team_id: string;
  source_key: string;
  name: string;
  source_type: string;
  expected_interval_minutes: number;
  health_status: "healthy" | "stale" | "failing" | "never";
  last_attempt_at: string | null;
  last_success_at: string | null;
  last_failure_at: string | null;
  last_error: string | null;
  last_summary: Record<string, number | boolean>;
  created_at: string;
  updated_at: string;
}

export interface InventorySyncRunPublic {
  id: string;
  source_id: string;
  status: string;
  reconcile_missing: boolean;
  summary: Record<string, number | boolean>;
  expires_at: string;
  applied_at: string | null;
  created_at: string;
}

export interface InventorySyncChange {
  action: "create" | "update" | "unchanged" | "missing";
  node_id: string | null;
  external_id: string | null;
  name: string;
  hostname: string | null;
  changed_fields: string[];
}

export interface InventorySyncRunDetail extends InventorySyncRunPublic {
  source: InventorySourcePublic;
  changes: InventorySyncChange[];
}

export interface PublicSettings {
  registration_enabled: boolean;
}

export interface AdminStats {
  total_users: number;
  total_teams: number;
  total_nodes: number;
}

export interface AdminTeamBrief {
  id: string;
  name: string;
  slug: string;
  role: string;
}

export interface AdminUserRow {
  id: string;
  email: string;
  full_name: string | null;
  is_active: boolean;
  is_superuser: boolean;
  created_at: string;
  teams: AdminTeamBrief[];
}

export interface AdminTeamRow {
  id: string;
  name: string;
  slug: string;
  owner_email: string | null;
  member_count: number;
  node_count: number;
  created_at: string;
}

export interface AdminMemberRow {
  id: string;
  user_id: string;
  email: string;
  full_name: string | null;
  role: string;
  joined_at: string;
}

export interface AdminTeamDetail extends AdminTeamRow {
  members: AdminMemberRow[];
}

export const api = {
  auth: {
    publicSettings() {
      return request<PublicSettings>("/api/auth/public-settings");
    },
    register(data: { email?: string; password: string; full_name?: string; team_name?: string; invite_token?: string; website?: string; cf_turnstile_token?: string }) {
      return request<TokenResponse>("/api/auth/register", { method: "POST", body: JSON.stringify(data) });
    },
    login(data: { email: string; password: string; website?: string; cf_turnstile_token?: string }) {
      return request<TokenResponse>("/api/auth/login", { method: "POST", body: JSON.stringify(data) });
    },
    refresh() {
      // Strict Mode can bootstrap auth twice. Refresh cookies rotate on use,
      // so overlapping requests must share a result to avoid replay revocation.
      if (!refreshRequest) {
        refreshRequest = request<TokenResponse>("/api/auth/refresh", { method: "POST" })
          .finally(() => { refreshRequest = null; });
      }
      return refreshRequest;
    },
    logout() {
      return request<{ message: string }>("/api/auth/logout", { method: "POST" });
    },
    me() {
      return request<UserPublic>("/api/auth/me");
    },
    updateProfile(data: { full_name?: string; email?: string; current_password?: string; new_password?: string }) {
      return request<UserPublic>("/api/auth/me", { method: "PATCH", body: JSON.stringify(data) });
    },
    listApiTokens() {
      return request<ApiTokenPublic[]>("/api/auth/api-tokens");
    },
    createApiToken(data: { name: string; expires_in_days: number | null }) {
      return request<ApiTokenCreated>("/api/auth/api-tokens", {
        method: "POST",
        body: JSON.stringify(data),
      });
    },
    revokeApiToken(tokenId: string) {
      return request<void>(`/api/auth/api-tokens/${tokenId}`, { method: "DELETE" });
    },
  },
  teams: {
    list() {
      return request<TeamPublic[]>("/api/teams");
    },
    create(data: { name: string; slug: string }) {
      return request<TeamPublic>("/api/teams", { method: "POST", body: JSON.stringify(data) });
    },
  },
  members: {
    list(teamId: string) {
      return request<MemberPublic[]>(`/api/teams/${teamId}/members`);
    },
    updateRole(teamId: string, membershipId: string, role: string) {
      return request<MemberPublic>(`/api/teams/${teamId}/members/${membershipId}`, {
        method: "PATCH",
        body: JSON.stringify({ role }),
      });
    },
    remove(teamId: string, membershipId: string) {
      return request<void>(`/api/teams/${teamId}/members/${membershipId}`, { method: "DELETE" });
    },
  },
  invites: {
    list(teamId: string) {
      return request<InvitePublic[]>(`/api/teams/${teamId}/invites`);
    },
    create(teamId: string, data: { email: string; role: string }) {
      return request<InviteCreated>(`/api/teams/${teamId}/invites`, {
        method: "POST",
        body: JSON.stringify(data),
      });
    },
    revoke(teamId: string, inviteId: string) {
      return request<void>(`/api/teams/${teamId}/invites/${inviteId}`, { method: "DELETE" });
    },
    getInfo(token: string) {
      return request<InviteInfo>(`/api/invites/${token}`);
    },
    accept(token: string) {
      return request<{ message: string; team_id: string; role: string }>(`/api/invites/${token}/accept`, {
        method: "POST",
      });
    },
  },
  registrationTokens: {
    list(teamId: string) {
      return request<RegistrationTokenPublic[]>(`/api/teams/${teamId}/registration-tokens`);
    },
    create(teamId: string, data: { label: string; max_uses?: number | null; allowed_kinds?: string[] | null; expires_in_days?: number | null }) {
      return request<RegistrationTokenCreated>(`/api/teams/${teamId}/registration-tokens`, {
        method: "POST",
        body: JSON.stringify(data),
      });
    },
    revoke(teamId: string, tokenId: string) {
      return request<void>(`/api/teams/${teamId}/registration-tokens/${tokenId}`, { method: "DELETE" });
    },
  },
  collections: {
    list(teamId: string, params: { node_id?: string; limit?: number; offset?: number } = {}) {
      const qs = new URLSearchParams();
      for (const [key, value] of Object.entries(params)) if (value !== undefined) qs.set(key, String(value));
      return request<CollectionPublic[]>(`/api/teams/${teamId}/collections?${qs}`);
    },
    get(teamId: string, id: string) { return request<CollectionPublic>(`/api/teams/${teamId}/collections/${id}`); },
    create(teamId: string, data: { name: string; description: string | null }) {
      return request<CollectionPublic>(`/api/teams/${teamId}/collections`, { method: "POST", body: JSON.stringify(data) });
    },
    update(teamId: string, id: string, data: { name: string; description: string | null }) {
      return request<CollectionPublic>(`/api/teams/${teamId}/collections/${id}`, { method: "PUT", body: JSON.stringify(data) });
    },
    delete(teamId: string, id: string) { return request<void>(`/api/teams/${teamId}/collections/${id}`, { method: "DELETE" }); },
    addNode(teamId: string, id: string, nodeId: string) { return request<void>(`/api/teams/${teamId}/collections/${id}/nodes/${nodeId}`, { method: "PUT" }); },
    removeNode(teamId: string, id: string, nodeId: string) { return request<void>(`/api/teams/${teamId}/collections/${id}/nodes/${nodeId}`, { method: "DELETE" }); },
  },
  nodes: {
    browse(teamId: string, params: URLSearchParams) {
      return request<NodeBrowsePage>(`/api/teams/${teamId}/nodes/browse?${params}`);
    },
    parentOptions(teamId: string, params: URLSearchParams) {
      return request<ParentOptions>(`/api/teams/${teamId}/nodes/parent-options?${params}`);
    },
    async exportBrowseAnsible(teamId: string, params: URLSearchParams) {
      const inventory = await request<{ _nodebyte_skipped?: number }>(`/api/teams/${teamId}/nodes/browse/export/ansible?${params}`);
      const url = URL.createObjectURL(new Blob([JSON.stringify(inventory, null, 2)], { type: "application/json" }));
      const link = document.createElement("a");
      link.href = url;
      link.download = "inventory.json";
      document.body.append(link);
      link.click();
      link.remove();
      window.setTimeout(() => URL.revokeObjectURL(url), 1000);
      return inventory._nodebyte_skipped ?? 0;
    },
    count(teamId: string) {
      return request<{ count: number }>(`/api/teams/${teamId}/nodes/count`);
    },
    stats(teamId: string, filters?: { scope: "inventory" | "knowledge"; lifecycle_status: NodePublic["lifecycle_status"][] }) {
      const query = new URLSearchParams();
      if (filters) {
        query.set("scope", filters.scope);
        filters.lifecycle_status.forEach((status) => query.append("lifecycle_status", status));
      }
      return request<NodeStats>(`/api/teams/${teamId}/nodes/stats${query.size ? `?${query}` : ""}`);
    },
    list(teamId: string, params?: NodeListParams) {
      const qs = new URLSearchParams();
      if (params?.scope) qs.set("scope", params.scope);
      if (params?.collection_id) qs.set("collection_id", params.collection_id);
      if (params?.q) qs.set("q", params.q);
      if (params?.parent_id) qs.set("parent_id", params.parent_id);
      if (params?.limit) qs.set("limit", String(params.limit));
      if (params?.offset) qs.set("offset", String(params.offset));
      if (params?.kind?.length) for (const k of params.kind) qs.append("kind", k);
      if (params?.has_url !== undefined && params.has_url !== null) qs.set("has_url", String(params.has_url));
      if (params?.tags?.length) for (const t of params.tags) qs.append("tags", t);
      if (params?.is_orphan !== undefined && params.is_orphan !== null) qs.set("is_orphan", String(params.is_orphan));
      if (params?.lifecycle_status?.length) for (const s of params.lifecycle_status) qs.append("lifecycle_status", s);
      if (params?.stale_after_days) qs.set("stale_after_days", String(params.stale_after_days));
      const q = qs.toString();
      return request<NodePublic[]>(`/api/teams/${teamId}/nodes${q ? `?${q}` : ""}`);
    },
    get(teamId: string, nodeId: string) {
      return request<NodePublic>(`/api/teams/${teamId}/nodes/${nodeId}`);
    },
    links(teamId: string, nodeId: string, params: { limit: number; offset: number }) {
      return request<NodePublic[]>(`/api/teams/${teamId}/nodes/${nodeId}/links?limit=${params.limit}&offset=${params.offset}`);
    },
    link(teamId: string, nodeId: string, relatedId: string) {
      return request<void>(`/api/teams/${teamId}/nodes/${nodeId}/links/${relatedId}`, { method: "PUT" });
    },
    unlink(teamId: string, nodeId: string, relatedId: string) {
      return request<void>(`/api/teams/${teamId}/nodes/${nodeId}/links/${relatedId}`, { method: "DELETE" });
    },
    create(teamId: string, data: Partial<NodePublic>) {
      return request<NodePublic>(`/api/teams/${teamId}/nodes`, { method: "POST", body: JSON.stringify(data) });
    },
    update(teamId: string, nodeId: string, data: Partial<NodePublic>) {
      return request<NodePublic>(`/api/teams/${teamId}/nodes/${nodeId}`, { method: "PATCH", body: JSON.stringify(data) });
    },
    delete(teamId: string, nodeId: string) {
      return request<void>(`/api/teams/${teamId}/nodes/${nodeId}`, { method: "DELETE" });
    },
    staleReview(teamId: string, staleAfterDays = 30) {
      return request<StaleReviewQueue>(
        `/api/teams/${teamId}/nodes/stale-review?stale_after_days=${staleAfterDays}`
      );
    },
    decideStaleReview(
      teamId: string,
      data: { node_ids: string[]; lifecycle_status: "active" | "ignored" | "retired"; owner_user_id?: string | null }
    ) {
      return request<{ affected: number }>(`/api/teams/${teamId}/nodes/stale-review/decide`, {
        method: "POST",
        body: JSON.stringify(data),
      });
    },
    bulkDelete(teamId: string, nodeIds: string[]) {
      return request<{ affected: number }>(`/api/teams/${teamId}/nodes/bulk-delete`, {
        method: "POST",
        body: JSON.stringify({ node_ids: nodeIds }),
      });
    },
    bulkTag(teamId: string, nodeIds: string[], add?: string[], remove?: string[]) {
      return request<{ affected: number }>(`/api/teams/${teamId}/nodes/bulk-tag`, {
        method: "POST",
        body: JSON.stringify({ node_ids: nodeIds, add: add ?? [], remove: remove ?? [] }),
      });
    },
    async exportAnsible(teamId: string, params?: {
      groups?: string[];
      q?: string;
      kind?: string[];
      tags?: string[];
      is_orphan?: boolean;
      has_url?: boolean;
    }): Promise<void> {
      const qs = new URLSearchParams();
      if (params?.groups?.length) for (const g of params.groups) qs.append("groups", g);
      if (params?.q) qs.set("q", params.q);
      if (params?.kind?.length) for (const k of params.kind) qs.append("kind", k);
      if (params?.tags?.length) for (const t of params.tags) qs.append("tags", t);
      if (params?.is_orphan !== undefined && params.is_orphan !== null) qs.set("is_orphan", String(params.is_orphan));
      if (params?.has_url !== undefined && params.has_url !== null) qs.set("has_url", String(params.has_url));
      const q = qs.toString();
      const url = `${BASE}/api/teams/${teamId}/nodes/export/ansible${q ? `?${q}` : ""}`;
      const headers: Record<string, string> = {};
      if (accessToken) headers["Authorization"] = `Bearer ${accessToken}`;
      const res = await fetch(url, { headers, credentials: "include" });
      if (!res.ok) {
        const body = await res.json();
        throw new ApiError(res.status, body);
      }
      const blob = await res.blob();
      const a = document.createElement("a");
      a.href = URL.createObjectURL(blob);
      a.download = "inventory.json";
      document.body.appendChild(a);
      a.click();
      a.remove();
      URL.revokeObjectURL(a.href);
    },
  },
  accountability: {
    auditEvents(teamId: string, params?: { actor_type?: string; resource_type?: string; action?: string; limit?: number; offset?: number }) {
      const qs = new URLSearchParams();
      if (params?.actor_type) qs.set("actor_type", params.actor_type);
      if (params?.resource_type) qs.set("resource_type", params.resource_type);
      if (params?.action) qs.set("action", params.action);
      if (params?.limit) qs.set("limit", String(params.limit));
      if (params?.offset) qs.set("offset", String(params.offset));
      const query = qs.toString();
      return request<AuditEventPage>(`/api/teams/${teamId}/audit-events${query ? `?${query}` : ""}`);
    },
    sources(teamId: string) {
      return request<{ sources: InventorySourcePublic[] }>(`/api/teams/${teamId}/inventory-sources`);
    },
    sourceRuns(teamId: string, sourceId: string, limit = 25) {
      return request<InventorySyncRunPublic[]>(`/api/teams/${teamId}/inventory-sources/${sourceId}/runs?limit=${limit}`);
    },
    syncRun(teamId: string, runId: string) {
      return request<InventorySyncRunDetail>(`/api/teams/${teamId}/inventory-sync-runs/${runId}`);
    },
    applySyncRun(teamId: string, runId: string, retireMissing: boolean) {
      return request<{ run_id: string; status: string; summary: Record<string, number> }>(`/api/teams/${teamId}/inventory-sync-runs/${runId}/apply`, {
        method: "POST",
        body: JSON.stringify({ retire_missing: retireMissing }),
      });
    },
  },
  admin: {
    stats() {
      return request<AdminStats>("/api/admin/stats");
    },
    listUsers(params?: { q?: string; limit?: number; offset?: number }) {
      const qs = new URLSearchParams();
      if (params?.q) qs.set("q", params.q);
      if (params?.limit) qs.set("limit", String(params.limit));
      if (params?.offset) qs.set("offset", String(params.offset));
      const q = qs.toString();
      return request<AdminUserRow[]>(`/api/admin/users${q ? `?${q}` : ""}`);
    },
    createUser(data: { email: string; password: string; full_name?: string; is_superuser?: boolean }) {
      return request<AdminUserRow>("/api/admin/users", { method: "POST", body: JSON.stringify(data) });
    },
    getUser(userId: string) {
      return request<AdminUserRow>(`/api/admin/users/${userId}`);
    },
    updateUser(userId: string, data: { is_active?: boolean; is_superuser?: boolean; email?: string; full_name?: string; new_password?: string }) {
      return request<AdminUserRow>(`/api/admin/users/${userId}`, {
        method: "PATCH",
        body: JSON.stringify(data),
      });
    },
    deleteUser(userId: string) {
      return request<void>(`/api/admin/users/${userId}`, { method: "DELETE" });
    },
    listTeams(params?: { q?: string; limit?: number; offset?: number }) {
      const qs = new URLSearchParams();
      if (params?.q) qs.set("q", params.q);
      if (params?.limit) qs.set("limit", String(params.limit));
      if (params?.offset) qs.set("offset", String(params.offset));
      const q = qs.toString();
      return request<AdminTeamRow[]>(`/api/admin/teams${q ? `?${q}` : ""}`);
    },
    createTeam(data: { name: string; owner_user_id: string }) {
      return request<AdminTeamRow>("/api/admin/teams", { method: "POST", body: JSON.stringify(data) });
    },
    getTeam(teamId: string) {
      return request<AdminTeamDetail>(`/api/admin/teams/${teamId}`);
    },
    updateTeam(teamId: string, data: { name?: string; slug?: string }) {
      return request<AdminTeamRow>(`/api/admin/teams/${teamId}`, {
        method: "PATCH",
        body: JSON.stringify(data),
      });
    },
    deleteTeam(teamId: string) {
      return request<void>(`/api/admin/teams/${teamId}`, { method: "DELETE" });
    },
    addMember(teamId: string, data: { email: string; role: string }) {
      return request<AdminMemberRow>(`/api/admin/teams/${teamId}/members`, {
        method: "POST",
        body: JSON.stringify(data),
      });
    },
    updateMember(teamId: string, membershipId: string, role: string) {
      return request<AdminMemberRow>(`/api/admin/teams/${teamId}/members/${membershipId}`, {
        method: "PATCH",
        body: JSON.stringify({ role }),
      });
    },
    removeMember(teamId: string, membershipId: string) {
      return request<void>(`/api/admin/teams/${teamId}/members/${membershipId}`, { method: "DELETE" });
    },
  },
};
