"use client";

import { useEffect, useState } from "react";
import { api, type NodePublic, type CollectionPublic } from "@/lib/api";
import { loadCollections, resourceError } from "@/lib/resources";
import { ResourceModal } from "@/components/resource-modal";
import { Input } from "@/components/ui/input";
import { Button } from "@/components/ui/button";
import { Spinner } from "@/components/ui/spinner";

export function ResourcePicker({
  teamId,
  title,
  exclude = [],
  excludeCollectionId,
  onPick,
  onPickMany,
  onClose,
}: {
  teamId: string;
  title: string;
  exclude?: string[];
  excludeCollectionId?: string;
  onClose: () => void;
} & (
  { onPick: (node: NodePublic) => Promise<void>; onPickMany?: never } |
  { onPick?: never; onPickMany: (nodes: NodePublic[]) => Promise<void> }
)) {
  const [query, setQuery] = useState("");
  const [nodes, setNodes] = useState<NodePublic[]>([]);
  const [offset, setOffset] = useState(0);
  const [more, setMore] = useState(false);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [selected, setSelected] = useState<NodePublic[]>([]);
  useEffect(() => {
    let cancelled = false;
    setLoading(true);
    setError("");
    const timer = setTimeout(() => {
      const params = new URLSearchParams({ scope: "all", q: query, limit: "50", offset: String(offset) });
      if (excludeCollectionId) params.set("exclude_collection_id", excludeCollectionId);
      const result = excludeCollectionId
        ? api.nodes.browse(teamId, params).then((page) => ({ nodes: page.nodes, more: page.next_offset !== null }))
        : api.nodes.list(teamId, { q: query, limit: 50, offset }).then((page) => ({ nodes: page, more: page.length === 50 }));
      result.then((page) => {
          if (!cancelled) {
            setNodes((previous) => (offset ? [...previous, ...page.nodes] : page.nodes));
            setMore(page.more);
          }
        })
        .catch((err) => {
          if (!cancelled) setError(resourceError(err));
        })
        .finally(() => {
          if (!cancelled) setLoading(false);
        });
    }, 180);
    return () => {
      cancelled = true;
      clearTimeout(timer);
    };
  }, [teamId, query, offset, excludeCollectionId]);
  async function confirm(callback: () => Promise<void>) {
    setBusy(true);
    setError("");
    try {
      await callback();
      onClose();
    } catch (err) {
      setError(resourceError(err));
    } finally {
      setBusy(false);
    }
  }
  const available = nodes.filter((n) => !exclude.includes(n.id));
  return (
    <ResourceModal title={title} onClose={onClose} busy={busy}>
      <Input
        aria-label="Find a resource"
        value={query}
        onChange={(e) => {
          setQuery(e.target.value);
          setOffset(0);
          setNodes([]);
        }}
        placeholder="Search names, summaries, notes, or tags…"
      />
      {error && (
        <p role="alert" className="mt-3 text-sm text-red-600 dark:text-red-400">
          {error}
        </p>
      )}
      {onPickMany && selected.length > 0 && (
        <div className="mt-3 rounded-lg border border-[hsl(var(--border))] p-3">
          <p className="text-sm font-medium">{selected.length} selected</p>
          <ul className="mt-2 flex flex-wrap gap-2" aria-label="Selected resources">
            {selected.map((node) => <li key={node.id}><Button type="button" size="sm" variant="outline" aria-label={`Remove ${node.name} from selection`} onClick={() => setSelected((current) => current.filter(({ id }) => id !== node.id))}>{node.name} ×</Button></li>)}
          </ul>
        </div>
      )}
      <div className="mt-4 space-y-2">
        {available.map((n) => (
          <button
            key={n.id}
            disabled={busy || loading}
            aria-pressed={onPickMany ? selected.some(({ id }) => id === n.id) : undefined}
            onClick={() => {
              if (onPick) void confirm(() => onPick(n));
              else setSelected((current) => current.some(({ id }) => id === n.id)
                ? current.filter(({ id }) => id !== n.id)
                : current.length < 200 ? [...current, n] : current);
            }}
            className="block w-full rounded-lg border border-[hsl(var(--border))] p-3 text-left hover:bg-[hsl(var(--muted))] disabled:opacity-50"
          >
            <span className="block text-sm font-medium">{n.name}</span>
            <span className="text-xs text-[hsl(var(--muted-foreground))]">
              {n.kind}
              {n.lifecycle_status !== "active" ? ` · ${n.lifecycle_status}` : ""}
              {n.summary ? ` · ${n.summary.slice(0, 100)}` : ""}
            </span>
          </button>
        ))}
      </div>
      {loading && <Spinner className="mx-auto my-5" />}
      {!loading && !error && !available.length && (
        <p className="my-5 text-sm text-[hsl(var(--muted-foreground))]">
          No matching resources on this page.
        </p>
      )}
      {more && (
        <Button
          className="mt-3"
          variant="outline"
          disabled={loading || busy}
          onClick={() => setOffset((v) => v + 50)}
        >
          Load more
        </Button>
      )}
      {onPickMany && <div className="mt-4 flex flex-wrap items-center justify-end gap-2">
        {selected.length >= 200 && <p className="text-sm">200 resources selected. Preview this batch or remove a resource to continue.</p>}
        <Button type="button" variant="outline" onClick={onClose} disabled={busy}>Cancel</Button>
        <Button type="button" onClick={() => confirm(() => onPickMany(selected))} disabled={!selected.length || busy}>Review selection</Button>
      </div>}
    </ResourceModal>
  );
}

export function CollectionPicker({
  teamId,
  exclude,
  onPick,
  onClose,
}: {
  teamId: string;
  exclude: string[];
  onPick: (collection: CollectionPublic) => Promise<void>;
  onClose: () => void;
}) {
  const [collections, setCollections] = useState<CollectionPublic[]>([]);
  const [loading, setLoading] = useState(true);
  const [query, setQuery] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  useEffect(() => {
    let cancelled = false;
    loadCollections(teamId, undefined, () => cancelled)
      .then((result) => {
        if (!cancelled) setCollections(result);
      })
      .catch((err) => {
        if (!cancelled) setError(resourceError(err));
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [teamId]);
  const available = collections.filter(
    (c) =>
      !exclude.includes(c.id) &&
      c.name.toLowerCase().includes(query.toLowerCase()),
  );
  async function pick(collection: CollectionPublic) {
    setBusy(true);
    setError("");
    try {
      await onPick(collection);
      onClose();
    } catch (err) {
      setError(resourceError(err));
    } finally {
      setBusy(false);
    }
  }
  return (
    <ResourceModal title="Add to a collection" onClose={onClose} busy={busy}>
      <Input
        aria-label="Find a collection"
        placeholder="Find a collection…"
        value={query}
        onChange={(e) => setQuery(e.target.value)}
      />
      {error && (
        <p role="alert" className="mt-3 text-sm text-red-600 dark:text-red-400">
          {error}
        </p>
      )}
      {loading ? (
        <Spinner className="mx-auto my-5" />
      ) : (
        <div className="mt-4 space-y-2">
          {available.map((c) => (
            <button
              key={c.id}
              disabled={busy}
              onClick={() => pick(c)}
              className="block w-full rounded-lg border border-[hsl(var(--border))] p-3 text-left text-sm hover:bg-[hsl(var(--muted))]"
            >
              {c.name}
            </button>
          ))}
          {!available.length && !error && (
            <p className="text-sm text-[hsl(var(--muted-foreground))]">
              No available collections. Create one from Collections, then add
              this resource.
            </p>
          )}
        </div>
      )}
    </ResourceModal>
  );
}
