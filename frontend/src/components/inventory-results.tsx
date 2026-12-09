"use client";

import Link from "next/link";
import { usePathname, useRouter, useSearchParams } from "next/navigation";
import { useEffect, useRef, useState } from "react";
import { ChevronRight, Download } from "lucide-react";
import { api, type BrowseNode, type NodeBrowsePage, type NodePublic } from "@/lib/api";
import { resourceError } from "@/lib/resources";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Spinner } from "@/components/ui/spinner";
import { resourceInputClass } from "@/components/resource-editor";
import { ResourceBatch, SelectVisible } from "@/components/resource-batch";
import { retainedInventorySelection, visibleInventoryNodes, visibleRows, type ChildrenPage } from "@/lib/inventory-rows";

const PAGE_SIZE = 40;
const FILTER_KEYS = ["q", "kind", "tags", "has_url", "is_orphan"] as const;
type LifecycleView = "active" | "archive" | "ignored" | "retired";

function filterParams(current: URLSearchParams, status: LifecycleView) {
  const query = new URLSearchParams({ scope: "inventory" });
  for (const key of FILTER_KEYS) {
    for (const value of current.getAll(key)) {
      if (value) query.append(key, value);
    }
  }
  for (const value of status === "archive" ? ["ignored", "retired"] : [status]) {
    query.append("lifecycle_status", value);
  }
  return query;
}

function lifecycleView(value: string | null): LifecycleView {
  if (value === "ignored" || value === "retired" || value === "archive") return value;
  return "active";
}

function InventoryFilters({ current, page, onChange }: {
  current: URLSearchParams;
  page: NodeBrowsePage | null;
  onChange: (values: Record<string, string>) => void;
}) {
  const kinds = page?.facets.kinds ?? [];
  const tags = page?.facets.tags ?? [];
  const activeKind = current.get("kind") || "";
  const activeTag = current.get("tags") || "";
  return (
    <div className="space-y-3">
      <form
        className="flex max-w-xl items-center gap-2"
        onSubmit={(event) => {
          event.preventDefault();
          onChange({ q: String(new FormData(event.currentTarget).get("q") ?? "").trim() });
        }}
      >
        <Input
          key={current.get("q")}
          name="q"
          aria-label="Search inventory"
          defaultValue={current.get("q") ?? ""}
          placeholder="Search inventory…"
        />
        <Button type="submit" variant="outline">Search</Button>
      </form>
      <div className="flex flex-wrap items-end gap-3">
        <label className="text-xs">
          Type
          <select className={resourceInputClass} value={activeKind} onChange={(event) => onChange({ kind: event.target.value })}>
            <option value="">All types</option>
            {activeKind && !kinds.some(({ value }) => value === activeKind) && <option value={activeKind}>{activeKind}</option>}
            {kinds.map(({ value, count }) => <option key={value} value={value}>{value} ({count})</option>)}
          </select>
        </label>
        <label className="text-xs">
          Tag
          <select className={resourceInputClass} value={activeTag} onChange={(event) => onChange({ tags: event.target.value })}>
            <option value="">All tags</option>
            {activeTag && !tags.some(({ value }) => value === activeTag) && <option value={activeTag}>{activeTag}</option>}
            {tags.map(({ value, count }) => <option key={value} value={value}>{value} ({count})</option>)}
          </select>
        </label>
        <label className="text-xs">
          Hierarchy
          <select className={resourceInputClass} value={current.get("is_orphan") ?? ""} onChange={(event) => onChange({ is_orphan: event.target.value })}>
            <option value="">All relationships</option>
            <option value="true">Root resources</option>
            <option value="false">Has parent</option>
          </select>
        </label>
        <label className="text-xs">
          Original link
          <select className={resourceInputClass} value={current.get("has_url") ?? ""} onChange={(event) => onChange({ has_url: event.target.value })}>
            <option value="">Any</option>
            <option value="true">Has link</option>
            <option value="false">No link</option>
          </select>
        </label>
        {FILTER_KEYS.some((key) => current.has(key)) && (
          <Button variant="ghost" onClick={() => onChange(Object.fromEntries(FILTER_KEYS.map((key) => [key, ""])))}>
            Clear filters
          </Button>
        )}
      </div>
    </div>
  );
}

function Status({ node }: { node: NodePublic }) {
  return <Badge variant={node.lifecycle_status === "active" ? "secondary" : "outline"} className="capitalize">{node.lifecycle_status}</Badge>;
}

function InventoryRows({ teamId, filters, page, table, grouped, canWrite, onOpen, onChanged }: {
  teamId: string;
  filters: string;
  page: NodeBrowsePage;
  table: boolean;
  grouped: boolean;
  canWrite: boolean;
  onOpen: (node: NodePublic) => void;
  onChanged: (message: string) => void;
}) {
  const [expanded, setExpanded] = useState(new Set<string>());
  const [children, setChildren] = useState<Record<string, ChildrenPage>>({});
  const [selection, setSelection] = useState(new Set<string>());
  const rows = visibleRows(page.nodes, grouped ? expanded : new Set<string>(), children);
  const visible = visibleInventoryNodes(rows);
  const selected = visible.filter((node) => selection.has(node.id));

  async function loadChildren(parent: BrowseNode, offset = 0) {
    const previous = children[parent.id]?.nodes ?? [];
    setChildren((all) => ({
      ...all,
      [parent.id]: { nodes: previous, next: null, loading: true },
    }));
    const params = new URLSearchParams(filters);
    params.set("parent_id", parent.id);
    params.set("limit", String(PAGE_SIZE));
    params.set("offset", String(offset));
    try {
      const result = await api.nodes.browse(teamId, params);
      setChildren((all) => ({
        ...all,
        [parent.id]: {
          nodes: offset ? [...previous, ...result.nodes] : result.nodes,
          next: result.next_offset,
          loading: false,
        },
      }));
    } catch (error) {
      setChildren((all) => ({
        ...all,
        [parent.id]: { nodes: previous, next: offset, loading: false, error: resourceError(error) },
      }));
    }
  }

  function toggleExpanded(node: BrowseNode) {
    const next = new Set(expanded);
    if (next.delete(node.id)) {
      const rowsAfterCollapse = visibleRows(page.nodes, next, children);
      setSelection((current) => retainedInventorySelection(current, rowsAfterCollapse));
    } else {
      next.add(node.id);
      if (!children[node.id]) void loadChildren(node);
    }
    setExpanded(next);
  }

  function toggle(node: BrowseNode) {
    setSelection((current) => {
      const next = new Set(current);
      if (!next.delete(node.id)) next.add(node.id);
      return next;
    });
  }

  const selectAll = <SelectVisible visible={visible} selected={selected} onChange={(checked) => setSelection(new Set(checked ? visible.map(({ id }) => id) : []))} />;

  return (
    <>
      {canWrite && <ResourceBatch
        teamId={teamId}
        selected={selected}
        onClear={() => setSelection(new Set())}
        onChanged={onChanged}
      />}
      {table ? (
        <div className="overflow-x-auto rounded-xl border border-[hsl(var(--border))]" tabIndex={0} role="region" aria-label="Scrollable inventory table">
          <table className="w-full min-w-[580px] text-left text-sm">
            <thead className="bg-[hsl(var(--muted))]">
              <tr>
                {canWrite && <th scope="col" className="p-3">{selectAll}</th>}
                <th scope="col" className="p-3">Resource</th>
                <th scope="col" className="p-3">Type</th>
                <th scope="col" className="p-3">Status</th>
                <th scope="col" className="p-3">Tags</th>
              </tr>
            </thead>
            <tbody>
              {rows.map((row) => {
                if ("parent" in row) {
                  return <tr key={`more-${row.parent.id}`} className="border-t border-[hsl(var(--border))]">
                    <td colSpan={canWrite ? 5 : 4} className="p-3">
                      {row.page.error && <p role="alert" className="text-sm text-red-600 dark:text-red-400">{row.page.error}</p>}
                      <Button variant="ghost" size="sm" disabled={row.page.loading} onClick={() => loadChildren(row.parent, row.page.next ?? 0)}>
                        {row.page.loading ? "Loading children…" : row.page.error ? "Retry loading children" : `Load more children of ${row.parent.name}`}
                      </Button>
                    </td>
                  </tr>;
                }
                const { node, depth } = row;
                return <tr key={node.id} className="border-t border-[hsl(var(--border))] hover:bg-[hsl(var(--muted))]/40">
                  {canWrite && <td className="p-3 align-top">
                    <input type="checkbox" aria-label={`Select ${node.name}`} checked={selection.has(node.id)} onChange={() => toggle(node)} />
                  </td>}
                  <td className="p-3" style={{ paddingLeft: `${12 + Math.min(depth, 8) * 18}px` }}>
                    <div className="flex items-start gap-1">
                      {grouped && node.child_count > 0 && (
                        <button
                          type="button"
                          onClick={() => toggleExpanded(node)}
                          aria-expanded={expanded.has(node.id)}
                          aria-label={`${expanded.has(node.id) ? "Collapse" : "Expand"} children of ${node.name}`}
                          className="rounded p-1 hover:bg-[hsl(var(--muted))]"
                        >
                          <ChevronRight aria-hidden="true" className={`h-4 w-4 ${expanded.has(node.id) ? "rotate-90" : ""}`} />
                        </button>
                      )}
                      <div className="min-w-0">
                        <button type="button" className="break-words text-left font-medium hover:underline" onClick={() => onOpen(node)}>{node.name}</button>
                        <p className="break-all text-xs text-[hsl(var(--muted-foreground))]">{node.hostname || node.ip || node.url}</p>
                        {node.parent_name && depth === 0 && <p className="text-xs text-[hsl(var(--muted-foreground))]">Parent {node.parent_name}</p>}
                      </div>
                    </div>
                  </td>
                  <td className="p-3 capitalize">{node.kind}</td>
                  <td className="p-3"><Status node={node} /></td>
                  <td className="max-w-48 p-3 break-words">{node.tags.join(", ") || "—"}</td>
                </tr>;
              })}
            </tbody>
          </table>
        </div>
      ) : (
        <div className="space-y-3">
          {canWrite && <label className="flex items-center gap-2 text-sm">{selectAll} Select visible resources</label>}
          <ul className="grid gap-3 sm:grid-cols-2">
            {page.nodes.map((node) => (
              <li key={node.id} className="flex items-start gap-3 rounded-xl border border-[hsl(var(--border))] p-4 hover:bg-[hsl(var(--muted))]/40">
                {canWrite && <input type="checkbox" className="mt-1.5" aria-label={`Select ${node.name}`} checked={selection.has(node.id)} onChange={() => toggle(node)} />}
                <button type="button" onClick={() => onOpen(node)} className="min-w-0 flex-1 space-y-2 text-left">
                  <span className="flex flex-wrap items-center justify-between gap-2">
                    <span className="break-words text-sm font-medium hover:underline">{node.name}</span>
                    <Status node={node} />
                  </span>
                  <span className="block break-all text-xs capitalize text-[hsl(var(--muted-foreground))]">
                    {[node.kind, node.hostname || node.ip || node.url].filter(Boolean).join(" · ")}
                  </span>
                  {node.parent_name && <span className="block text-xs text-[hsl(var(--muted-foreground))]">Parent {node.parent_name}</span>}
                  {(node.summary || node.notes) && <span className="line-clamp-2 break-words text-sm">{node.summary || node.notes}</span>}
                  {node.tags.length > 0 && <span className="block break-words text-xs text-[hsl(var(--muted-foreground))]">{node.tags.join(", ")}</span>}
                </button>
              </li>
            ))}
          </ul>
        </div>
      )}
    </>
  );
}

export function InventoryResults({ teamId, canWrite, revision, onOpen, onChanged }: {
  teamId: string;
  canWrite: boolean;
  revision: number;
  onOpen: (node: NodePublic) => void;
  onChanged: (message: string) => void;
}) {
  const pathname = usePathname();
  const router = useRouter();
  const search = useSearchParams();
  const current = new URLSearchParams(search.toString());
  const status = lifecycleView(search.get("status"));
  const table = search.get("layout") === "table";
  const grouped = table && search.get("group") === "parent";
  const offsetInput = Number(search.get("offset"));
  const offset = Number.isSafeInteger(offsetInput) && offsetInput > 0 ? offsetInput : 0;
  const filters = filterParams(current, status).toString();
  const queryKey = `${teamId}:${filters}:${offset}:${grouped}:${revision}`;
  const [result, setResult] = useState<{ key: string; page: NodeBrowsePage } | null>(null);
  const [failure, setFailure] = useState<{ key: string; error: string } | null>(null);
  const [retry, setRetry] = useState(0);
  const [exporting, setExporting] = useState(false);
  const [exportError, setExportError] = useState("");
  const [exportNotice, setExportNotice] = useState("");
  const latest = useRef(queryKey);
  useEffect(() => {
    latest.current = queryKey;
  }, [queryKey]);
  const requestKey = `${queryKey}:${retry}`;
  const page = result?.key === requestKey ? result.page : null;
  const error = failure?.key === requestKey ? failure.error : "";
  const facetPage = result?.key.startsWith(`${teamId}:`) ? result.page : null;

  useEffect(() => {
    let cancelled = false;
    const params = new URLSearchParams(filters);
    params.set("limit", String(PAGE_SIZE));
    params.set("offset", String(offset));
    if (grouped) params.set("group_roots", "true");
    api.nodes.browse(teamId, params).then(
      (data) => { if (!cancelled) setResult({ key: requestKey, page: data }); },
      (reason: unknown) => { if (!cancelled) setFailure({ key: requestKey, error: resourceError(reason) }); },
    );
    return () => { cancelled = true; };
  }, [teamId, filters, offset, grouped, requestKey]);

  function change(values: Record<string, string>, resetPage = true) {
    const next = new URLSearchParams(search.toString());
    if (resetPage) next.delete("offset");
    for (const [key, value] of Object.entries(values)) {
      if (value) next.set(key, value);
      else next.delete(key);
    }
    setExportError("");
    setExportNotice("");
    router.replace(`${pathname}${next.size ? `?${next}` : ""}`, { scroll: false });
  }

  async function exportInventory() {
    setExporting(true);
    setExportError("");
    setExportNotice("");
    try {
      const skipped = await api.nodes.exportBrowseAnsible(teamId, new URLSearchParams(filters));
      if (skipped && latest.current === queryKey) {
        setExportNotice(`Export skipped ${skipped} ${skipped === 1 ? "resource" : "resources"} without a hostname or IP address.`);
      }
    } catch (reason) {
      if (latest.current === queryKey) setExportError(resourceError(reason));
    } finally {
      setExporting(false);
    }
  }

  return (
    <section aria-label="Inventory results" className="space-y-5">
      <div className="flex flex-wrap justify-between gap-3">
        <div className="flex flex-wrap gap-2" role="group" aria-label="Inventory status">
          <Button size="sm" variant={status === "active" ? "default" : "outline"} aria-pressed={status === "active"} onClick={() => change({ status: "" })}>Active</Button>
          <Button size="sm" variant={status === "active" ? "outline" : "default"} aria-pressed={status !== "active"} onClick={() => change({ status: "archive" })}>Archive</Button>
          {status !== "active" && <select className={resourceInputClass} aria-label="Archived status" value={status} onChange={(event) => change({ status: event.target.value })}>
            <option value="archive">All archived</option>
            <option value="ignored">Ignored</option>
            <option value="retired">Retired</option>
          </select>}
        </div>
        <div className="flex flex-wrap gap-2" role="group" aria-label="Inventory view">
          <Button size="sm" variant={table ? "outline" : "default"} aria-pressed={!table} onClick={() => change({ layout: "", group: "" }, grouped)}>Cards</Button>
          <Button size="sm" variant={table ? "default" : "outline"} aria-pressed={table} onClick={() => change({ layout: "table" }, false)}>Table</Button>
          {table && <Button size="sm" variant="outline" aria-pressed={grouped} onClick={() => change({ group: grouped ? "" : "parent" })}>Group by parent</Button>}
        </div>
      </div>
      <InventoryFilters current={current} page={facetPage} onChange={change} />
      <div className="flex flex-wrap items-center justify-between gap-3">
        <p aria-live="polite" className="text-sm">
          {page ? `${page.total.toLocaleString()} matching ${page.total === 1 ? "resource" : "resources"}` : error ? "Inventory unavailable" : "Loading inventory…"}
        </p>
        <div className="flex flex-wrap gap-2">
          {canWrite && <Button asChild size="sm" variant="outline"><Link href="/dashboard/organize">Organize backlog</Link></Button>}
          <Button size="sm" variant="outline" onClick={exportInventory} disabled={exporting || !page?.total}>
            <Download aria-hidden="true" className="h-4 w-4" />{exporting ? "Exporting…" : "Export all matches (Ansible)"}
          </Button>
        </div>
      </div>
      {exportError && <p role="alert" className="text-sm text-red-600 dark:text-red-400">{exportError}</p>}
      {exportNotice && <p role="status" className="text-sm">{exportNotice}</p>}
      {error ? (
        <div role="alert" className="space-y-2 rounded-lg border border-red-300 p-4 text-sm">
          <p>{error}</p>
          <Button size="sm" variant="outline" onClick={() => setRetry((count) => count + 1)}>Retry</Button>
        </div>
      ) : !page ? <Spinner className="my-8" /> : (
        <>
          {page.nodes.length > 0 ? <InventoryRows
            key={`${requestKey}:${table}`}
            teamId={teamId}
            filters={filters}
            page={page}
            table={table}
            grouped={grouped}
            canWrite={canWrite}
            onOpen={onOpen}
            onChanged={onChanged}
          /> : <p className="rounded-xl border border-dashed border-[hsl(var(--border))] p-8 text-center text-sm">
            {page.total ? "There are no resources on this page." : "No resources match this view."}
          </p>}
          {(offset > 0 || page.next_offset !== null) && (
            <nav aria-label="Inventory pages" className="flex flex-wrap items-center justify-between gap-3">
              <Button variant="outline" size="sm" disabled={!offset} onClick={() => change({ offset: offset > PAGE_SIZE ? String(offset - PAGE_SIZE) : "" }, false)}>Previous</Button>
              {page.nodes.length > 0 && <p className="text-sm">{offset + 1}–{offset + page.nodes.length} of {page.page_total} {grouped ? "groups" : "resources"}</p>}
              <Button variant="outline" size="sm" disabled={page.next_offset === null} onClick={() => change({ offset: String(page.next_offset) }, false)}>Next</Button>
            </nav>
          )}
        </>
      )}
    </section>
  );
}
