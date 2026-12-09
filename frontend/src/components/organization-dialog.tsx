"use client";

import { useEffect, useId, useRef, useState } from "react";
import { ResourceModal } from "@/components/resource-modal";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { ParentPicker } from "@/components/parent-picker";
import { ApiError, type CollectionPublic } from "@/lib/api";
import { loadCollections, resourceError } from "@/lib/resources";
import {
  organizationApi,
  organizationError,
  organizationValue,
  type OrganizationAction,
  type OrganizationPreview,
  type OrganizationRequest,
} from "@/lib/organization";

const actions = {
  tags: "Add or remove tags",
  collection: "Change collection membership",
  parent: "Move to a parent or top level",
  knowledge: "Move references to Knowledge",
};
const control = "block w-full rounded-md border border-[hsl(var(--border))] bg-[hsl(var(--background))] px-3 py-2 text-sm";
const muted = "text-sm text-[hsl(var(--muted-foreground))]";
const errorStyle = "text-sm text-red-600 dark:text-red-400";

function parseTags(value: string) {
  return [...new Set(value.split(",").map((tag) => tag.trim()).filter(Boolean))];
}

export function OrganizationDialog({
  teamId,
  nodeIds,
  initialAction = "tags",
  initialCollectionId = "",
  onApplied,
  onClose,
}: {
  teamId: string;
  nodeIds: string[];
  initialAction?: OrganizationAction["type"];
  initialCollectionId?: string;
  onApplied: (affected: number) => void;
  onClose: () => void;
}) {
  const actionId = useId();
  const [action, setAction] = useState(initialAction);
  const [addTags, setAddTags] = useState("");
  const [removeTags, setRemoveTags] = useState("");
  const [collection, setCollection] = useState(initialCollectionId);
  const [membership, setMembership] = useState<"add" | "remove">("add");
  const [parentId, setParentId] = useState<string | null>(null);
  const [topLevel, setTopLevel] = useState(false);
  const [kind, setKind] = useState<"link" | "document" | "channel">("link");
  const [confirmed, setConfirmed] = useState<{ payload: OrganizationRequest; preview: OrganizationPreview } | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const heading = useRef<HTMLHeadingElement>(null);
  useEffect(() => {
    if (confirmed) heading.current?.focus();
  }, [confirmed]);

  const availableOptions: Record<OrganizationAction["type"], OrganizationAction> = {
    tags: { type: "tags", add: parseTags(addTags), remove: parseTags(removeTags) },
    collection: { type: "collection", collection_id: collection, membership },
    parent: { type: "parent", parent_id: topLevel ? null : parentId },
    knowledge: { type: "knowledge", kind },
  };
  const options = availableOptions[action];
  const ready =
    nodeIds.length > 0 &&
    (options.type === "tags"
      ? options.add.length || options.remove.length
      : options.type === "collection"
        ? collection
        : options.type === "parent"
          ? topLevel || parentId
          : true);

  async function preview() {
    setBusy(true);
    setError("");
    const payload = { node_ids: [...nodeIds], action: options };
    try {
      setConfirmed({ payload, preview: await organizationApi.preview(teamId, payload) });
    } catch (err) {
      setError(organizationError(err));
    } finally {
      setBusy(false);
    }
  }

  async function apply() {
    if (!confirmed?.preview.preview_token) return;
    setBusy(true);
    setError("");
    try {
      const result = await organizationApi.apply(teamId, confirmed.payload, confirmed.preview.preview_token);
      onApplied(result.affected);
    } catch (err) {
      setError(organizationError(err));
      if (err instanceof ApiError && err.status === 409) {
        setConfirmed({ ...confirmed, preview: { ...confirmed.preview, preview_token: null } });
      }
    } finally {
      setBusy(false);
    }
  }

  return (
    <ResourceModal title="Organize resources" busy={busy} onClose={onClose}>
      {confirmed ? (
        <div className="space-y-4">
          <h3 ref={heading} tabIndex={-1} className="font-medium">Review changes</h3>
          <p className={muted}>
            {confirmed.preview.affected} to update · {confirmed.preview.unchanged} unchanged
            {confirmed.preview.conflicts > 0 ? ` · ${confirmed.preview.conflicts} require review` : ""}
          </p>
          <ul className="divide-y divide-[hsl(var(--border))] rounded-lg border border-[hsl(var(--border))]">
            {confirmed.preview.rows.map((row) => (
              <li key={row.id} className="space-y-1 p-3">
                <div className="break-words text-sm font-medium">{row.resource?.name ?? "Unavailable resource"}</div>
                {row.resource && (
                  <div className="break-all text-xs text-[hsl(var(--muted-foreground))]">
                    {[row.resource.kind, row.resource.hostname || row.resource.url, row.resource.lifecycle_status].filter(Boolean).join(" · ")}
                  </div>
                )}
                {row.conflict ? (
                  <p className={errorStyle}>{row.conflict}</p>
                ) : row.change ? (
                  <p className="break-words text-sm">
                    <span className="capitalize">{row.change.field}</span>
                    {" · "}<span className="text-[hsl(var(--muted-foreground))]">{organizationValue(row.change.before)}</span>
                    {" → "}<span className="font-medium">{organizationValue(row.change.after)}</span>
                  </p>
                ) : (
                  <p className={muted}>Already up to date</p>
                )}
              </li>
            ))}
          </ul>
          {confirmed.preview.conflicts > 0 && <p className={muted}>Resolve the conflicts or adjust your selection to apply this batch.</p>}
          {error && <p role="alert" className={errorStyle}>{error}</p>}
          <div className="flex flex-wrap justify-end gap-2">
            <Button type="button" variant="outline" onClick={() => { setConfirmed(null); setError(""); }} disabled={busy}>
              Back to options
            </Button>
            <Button type="button" onClick={apply} disabled={busy || !confirmed.preview.preview_token}>
              {busy ? "Applying…" : `Apply to ${confirmed.preview.affected} ${confirmed.preview.affected === 1 ? "resource" : "resources"}`}
            </Button>
          </div>
        </div>
      ) : (
        <form className="space-y-4" onSubmit={(event) => { event.preventDefault(); if (ready && !busy) void preview(); }}>
          <p className={muted}>{nodeIds.length} selected</p>
          <label className="block space-y-1 text-sm font-medium" htmlFor={actionId}>
            <span>Action</span>
            <select id={actionId} className={control} value={action} onChange={(event) => {
              setAction(event.target.value as OrganizationAction["type"]);
              setError("");
            }} disabled={busy}>
              {Object.entries(actions).map(([value, label]) => <option key={value} value={value}>{label}</option>)}
            </select>
          </label>
          {action === "tags" && (
            <div className="grid gap-3 sm:grid-cols-2">
              <label className="block space-y-1 text-sm font-medium">
                <span>Tags to add</span>
                <Input placeholder="Comma-separated" value={addTags} onChange={(e) => setAddTags(e.target.value)} disabled={busy} />
              </label>
              <label className="block space-y-1 text-sm font-medium">
                <span>Tags to remove</span>
                <Input placeholder="Comma-separated" value={removeTags} onChange={(e) => setRemoveTags(e.target.value)} disabled={busy} />
              </label>
            </div>
          )}
          {action === "collection" && (
            <div className="space-y-3">
              <label className="block space-y-1 text-sm font-medium">
                <span>Membership</span>
                <select className={control} value={membership} onChange={(e) => setMembership(e.target.value as "add" | "remove")} disabled={busy}>
                  <option value="add">Add to collection</option>
                  <option value="remove">Remove from collection</option>
                </select>
              </label>
              <CollectionInput teamId={teamId} value={collection} onChange={setCollection} disabled={busy} />
            </div>
          )}
          {action === "parent" && (
            <div className="space-y-3">
              <label className="flex items-center gap-2 text-sm">
                <input type="checkbox" className="h-4 w-4" checked={topLevel} onChange={(e) => setTopLevel(e.target.checked)} disabled={busy} />
                Move to top level
              </label>
              {!topLevel && <ParentPicker
                teamId={teamId}
                nodeId={nodeIds.length === 1 ? nodeIds[0] : undefined}
                value={parentId}
                onChange={setParentId}
                disabled={busy}
              />}
            </div>
          )}
          {action === "knowledge" && (
            <div className="space-y-2">
              <label className="block space-y-1 text-sm font-medium">
                <span>Resource type</span>
                <select className={control} value={kind} onChange={(e) => setKind(e.target.value as typeof kind)} disabled={busy}>
                  <option value="link">Link</option>
                  <option value="document">Document</option>
                  <option value="channel">Channel</option>
                </select>
              </label>
              <p className={muted}>Moves manually tracked Site and Other records with a web link. Their details and relationships are retained.</p>
            </div>
          )}
          {error && <p role="alert" className={errorStyle}>{error}</p>}
          <div className="flex justify-end">
            <Button type="submit" disabled={busy || !ready}>{busy ? "Preparing…" : "Preview changes"}</Button>
          </div>
        </form>
      )}
    </ResourceModal>
  );
}

function CollectionInput({
  teamId,
  value,
  onChange,
  disabled,
}: {
  teamId: string;
  value: string;
  onChange: (id: string) => void;
  disabled: boolean;
}) {
  const [result, setResult] = useState<{ collections: CollectionPublic[]; error?: string } | null>(null);
  useEffect(() => {
    let cancelled = false;
    loadCollections(teamId, undefined, () => cancelled)
      .then((collections) => { if (!cancelled) setResult({ collections }); })
      .catch((error: unknown) => { if (!cancelled) setResult({ collections: [], error: resourceError(error) }); });
    return () => { cancelled = true; };
  }, [teamId]);
  if (!result) return <p role="status" className={muted}>Loading collections…</p>;
  if (result.error) return <p role="alert" className={errorStyle}>{result.error}</p>;
  if (!result.collections.length) return <p className={muted}>Create a collection to assign these resources.</p>;
  return (
    <label className="block space-y-1 text-sm font-medium">
      <span>Collection</span>
      <select className={control} value={value} onChange={(e) => onChange(e.target.value)} disabled={disabled}>
        <option value="">Choose a collection</option>
        {result.collections.map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}
      </select>
    </label>
  );
}
