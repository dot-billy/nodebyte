"use client";

import { useEffect, useState } from "react";
import { api, type NodePublic, type ParentOptions } from "@/lib/api";
import { resourceError } from "@/lib/resources";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";

const PAGE_SIZE = 12;

export function ParentPicker({ teamId, nodeId, value, onChange, disabled }: {
  teamId: string;
  nodeId?: string;
  value: string | null;
  onChange: (value: string | null) => void;
  disabled?: boolean;
}) {
  const [open, setOpen] = useState(false);
  const [query, setQuery] = useState("");
  const [offset, setOffset] = useState(0);
  const [retry, setRetry] = useState(0);
  const [parent, setParent] = useState<NodePublic | null>(null);
  const [result, setResult] = useState<{ key: string; page?: ParentOptions; error?: string }>();
  const key = JSON.stringify([teamId, nodeId, query, offset, retry]);
  const current = result?.key === key ? result : undefined;

  useEffect(() => {
    if (!value) return;
    let cancelled = false;
    api.nodes.get(teamId, value).then(
      (node) => { if (!cancelled) setParent(node); },
      () => { if (!cancelled) setParent(null); },
    );
    return () => { cancelled = true; };
  }, [teamId, value]);

  useEffect(() => {
    if (!open) return;
    let cancelled = false;
    const timer = window.setTimeout(() => {
      const params = new URLSearchParams({ q: query, limit: String(PAGE_SIZE), offset: String(offset) });
      if (nodeId) params.set("node_id", nodeId);
      api.nodes.parentOptions(teamId, params).then(
        (page) => { if (!cancelled) setResult({ key, page }); },
        (error: unknown) => { if (!cancelled) setResult({ key, error: resourceError(error) }); },
      );
    }, 180);
    return () => { cancelled = true; window.clearTimeout(timer); };
  }, [open, teamId, nodeId, query, offset, key]);

  return (
    <fieldset className="space-y-2 rounded-lg border border-[hsl(var(--border))] p-3" disabled={disabled}>
      <legend className="px-1 text-sm font-medium">Parent resource</legend>
      <div className="flex flex-wrap items-center justify-between gap-2">
        <p className="break-words text-sm">{value ? (parent?.id === value ? parent.name : "Current parent") : "No parent"}</p>
        <div className="flex gap-2">
          <Button type="button" variant="outline" size="sm" aria-expanded={open} onClick={() => setOpen(!open)}>
            {open ? "Close picker" : "Choose parent"}
          </Button>
          {value && <Button type="button" variant="ghost" size="sm" onClick={() => { onChange(null); setOpen(false); }}>Remove parent</Button>}
        </div>
      </div>
      {open && <div className="space-y-2">
        <Input
          autoFocus
          aria-label="Search eligible parents"
          placeholder="Search by resource name or hostname…"
          value={query}
          onChange={(event) => { setQuery(event.target.value); setOffset(0); }}
        />
        {!current ? <p role="status" className="text-sm">Searching parent resources…</p> :
          current.error ? <div role="alert" className="space-y-2 text-sm">
            <p>{current.error}</p>
            <Button type="button" size="sm" variant="outline" onClick={() => setRetry((n) => n + 1)}>Retry</Button>
          </div> : current.page && (
            <>
              {current.page.nodes.length ? <ul className="max-h-56 divide-y divide-[hsl(var(--border))] overflow-auto rounded border border-[hsl(var(--border))]">
                {current.page.nodes.map((node) => <li key={node.id}>
                  <button type="button" className="block w-full px-3 py-2 text-left text-sm hover:bg-[hsl(var(--muted))]" onClick={() => {
                    setParent(node);
                    onChange(node.id);
                    setOpen(false);
                  }}>
                    <span className="block font-medium">{node.name}</span>
                    <span className="break-all text-xs text-[hsl(var(--muted-foreground))]">{[node.kind, node.hostname || node.ip || node.url].filter(Boolean).join(" · ")}</span>
                  </button>
                </li>)}
              </ul> : <p className="text-sm">No eligible parent matches your search.</p>}
              {(offset > 0 || current.page.next_offset !== null) && <div className="flex justify-between gap-2">
                <Button type="button" size="sm" variant="outline" disabled={!offset} onClick={() => setOffset(Math.max(0, offset - PAGE_SIZE))}>Previous parents</Button>
                <Button type="button" size="sm" variant="outline" disabled={current.page.next_offset === null} onClick={() => setOffset(current.page?.next_offset ?? 0)}>Next parents</Button>
              </div>}
            </>
          )}
      </div>}
    </fieldset>
  );
}
