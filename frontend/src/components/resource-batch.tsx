"use client";

import { useEffect, useRef, useState } from "react";
import { api, type NodePublic } from "@/lib/api";
import { resourceError } from "@/lib/resources";
import { OrganizationDialog } from "@/components/organization-dialog";
import { ResourceModal } from "@/components/resource-modal";
import { Button } from "@/components/ui/button";

export function SelectVisible({ visible, selected, onChange }: {
  visible: NodePublic[];
  selected: NodePublic[];
  onChange: (checked: boolean) => void;
}) {
  const ref = useRef<HTMLInputElement>(null);
  const all = visible.length > 0 && visible.length === selected.length;
  useEffect(() => {
    if (ref.current) ref.current.indeterminate = selected.length > 0 && !all;
  }, [all, selected.length]);
  return <input
    ref={ref}
    type="checkbox"
    aria-label="Select all visible resources"
    checked={all}
    disabled={!visible.length}
    onChange={(event) => onChange(event.target.checked)}
  />;
}

export function ConfirmResourceAction({ title, description, items, onApply, onClose }: {
  title: string;
  description: string;
  items: NodePublic[];
  onApply: () => Promise<void>;
  onClose: () => void;
}) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  async function apply() {
    setBusy(true);
    setError("");
    try {
      await onApply();
      onClose();
    } catch (reason) {
      setError(resourceError(reason));
    } finally {
      setBusy(false);
    }
  }
  return <ResourceModal title={title} onClose={onClose} busy={busy}>
    <p className="mb-3 text-sm">{description}</p>
    {error && <p role="alert" className="mb-3 text-sm text-red-600 dark:text-red-400">{error}</p>}
    <ul className="max-h-64 divide-y divide-[hsl(var(--border))] overflow-auto rounded-md border border-[hsl(var(--border))] text-sm">
      {items.map((node) => <li key={node.id} className="break-words p-3">
        <p className="font-medium">{node.name}</p>
        <p className="text-xs text-[hsl(var(--muted-foreground))]">
          {[node.kind, node.hostname || node.ip || node.url, node.lifecycle_status].filter(Boolean).join(" · ")}
        </p>
        <p className="text-xs text-[hsl(var(--muted-foreground))]">{node.id}</p>
      </li>)}
    </ul>
    <div className="mt-4 flex justify-end gap-2">
      <Button type="button" variant="outline" onClick={onClose} disabled={busy}>Cancel</Button>
      <Button type="button" onClick={apply} disabled={busy}>{busy ? "Applying…" : title}</Button>
    </div>
  </ResourceModal>;
}

type Action = "organize" | "retire" | "restore" | "delete";

function batchDescription(action: Action) {
  if (action === "delete") return "Permanently remove the listed records and their links. Unselected children remain with no parent.";
  if (action === "restore") return "Return the listed records to active inventory.";
  return "Move the listed records to the archive.";
}

export function ResourceBatch({ teamId, selected, onClear, onChanged, organizationOnly = false }: {
  teamId: string;
  selected: NodePublic[];
  onClear: () => void;
  onChanged: (message: string) => void;
  organizationOnly?: boolean;
}) {
  const [pending, setPending] = useState<{ action: Action; items: NodePublic[] } | null>(null);
  const open = (action: Action) => setPending({ action, items: selected });
  const allowed = selected.length <= 200;
  const allActive = selected.every((node) => node.lifecycle_status === "active");
  const allArchived = selected.every((node) => node.lifecycle_status !== "active");
  const actionTitle = pending?.action === "delete" ? "Delete permanently" : pending?.action === "restore" ? "Restore to active" : "Retire";
  return (
    <>
      {selected.length > 0 && <div className="flex flex-wrap items-center gap-2 rounded-lg bg-[hsl(var(--muted))] p-3">
        <p className="mr-2 text-sm font-medium" role="status">{selected.length} selected</p>
        <Button size="sm" variant="outline" disabled={!allowed} onClick={() => open("organize")}>Organize</Button>
        {!organizationOnly && allActive && <Button size="sm" variant="outline" disabled={!allowed} onClick={() => open("retire")}>Retire</Button>}
        {!organizationOnly && allArchived && <>
          <Button size="sm" variant="outline" disabled={!allowed} onClick={() => open("restore")}>Restore</Button>
          <Button size="sm" variant="ghost" disabled={!allowed} onClick={() => open("delete")}>Delete permanently</Button>
        </>}
        <Button size="sm" variant="ghost" onClick={onClear}>Clear selection</Button>
        {!allowed && <p className="w-full text-sm">Select at most 200 resources for one action.</p>}
      </div>}
      {pending?.action === "organize" && <OrganizationDialog
        teamId={teamId}
        nodeIds={pending.items.map(({ id }) => id)}
        onClose={() => setPending(null)}
        onApplied={() => {
          setPending(null);
          onClear();
          onChanged("Organization changes applied.");
        }}
      />}
      {pending && pending.action !== "organize" && <ConfirmResourceAction
        title={actionTitle}
        description={batchDescription(pending.action)}
        items={pending.items}
        onClose={() => setPending(null)}
        onApply={async () => {
          const ids = pending.items.map(({ id }) => id);
          const result = pending.action === "delete"
            ? await api.nodes.bulkDelete(teamId, ids)
            : await api.nodes.decideStaleReview(teamId, { node_ids: ids, lifecycle_status: pending.action === "restore" ? "active" : "retired" });
          onClear();
          const outcome = pending.action === "delete" ? "deleted" : pending.action === "restore" ? "restored" : "retired";
          onChanged(`${result.affected} of ${ids.length} selected records ${outcome}.`);
        }}
      />}
    </>
  );
}
