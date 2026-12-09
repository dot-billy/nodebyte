import { ApiError, request } from "@/lib/api";

type Reference = { id: string; name: string };

export type OrganizationResource = Reference & {
  kind: string;
  hostname: string | null;
  url: string | null;
  lifecycle_status: string;
};

export type OrganizationAction =
  | { type: "tags"; add: string[]; remove: string[] }
  | { type: "collection"; collection_id: string; membership: "add" | "remove" }
  | { type: "parent"; parent_id: string | null }
  | { type: "knowledge"; kind: "link" | "document" | "channel" };

export type OrganizationRequest = { node_ids: string[]; action: OrganizationAction };
export type OrganizationValue = Reference | string[] | string | null;
export type MatchBy = "url" | "hostname" | "name";

export type OrganizationPreview = {
  rows: {
    id: string;
    resource: OrganizationResource | null;
    conflict: string | null;
    change: { field: string; before: OrganizationValue; after: OrganizationValue } | null;
  }[];
  affected: number;
  unchanged: number;
  conflicts: number;
  preview_token: string | null;
};

export type DuplicateCandidate = {
  resource: OrganizationResource;
  key: string;
  matches: number;
};

type CandidatePage<T> = { resources: T[]; next_offset: number | null };

const endpoint = (teamId: string) => `/api/teams/${teamId}/organization`;

export const organizationApi = {
  preview(teamId: string, payload: OrganizationRequest) {
    return request<OrganizationPreview>(`${endpoint(teamId)}/preview`, {
      method: "POST",
      body: JSON.stringify(payload),
    });
  },
  apply(teamId: string, payload: OrganizationRequest, previewToken: string) {
    return request<{ affected: number }>(`${endpoint(teamId)}/apply`, {
      method: "POST",
      body: JSON.stringify({ ...payload, preview_token: previewToken }),
    });
  },
  legacyLinks(teamId: string, offset: number) {
    return request<CandidatePage<OrganizationResource>>(`${endpoint(teamId)}/legacy-links?offset=${offset}`);
  },
  duplicates(teamId: string, offset: number, matchBy: MatchBy) {
    return request<CandidatePage<DuplicateCandidate>>(
      `${endpoint(teamId)}/duplicates?offset=${offset}&match_by=${matchBy}`,
    );
  },
};

export function organizationError(error: unknown) {
  if (error instanceof ApiError && Array.isArray(error.body.detail)) {
    return error.body.detail.map((issue: { msg?: string }) => issue.msg).filter(Boolean).join(". ");
  }
  return error instanceof Error ? error.message : "Organization request failed. Try again.";
}

export function organizationValue(value: OrganizationValue) {
  if (Array.isArray(value)) return value.length ? value.join(", ") : "None";
  if (value && typeof value === "object") return value.name;
  return value ?? "None";
}
