"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { OrganizationDialog } from "@/components/organization-dialog";
import { Button } from "@/components/ui/button";
import { Spinner } from "@/components/ui/spinner";
import { type TeamPublic } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import {
  organizationApi,
  organizationError,
  type DuplicateCandidate,
  type MatchBy,
  type OrganizationResource,
} from "@/lib/organization";
import { resourceHref } from "@/lib/resources";

const pageSize = 50;
const muted = "text-sm text-[hsl(var(--muted-foreground))]";

export default function OrganizePage() {
  const { activeTeam } = useAuth();
  if (!activeTeam) return null;
  return <OrganizeWorkspace key={activeTeam.id} team={activeTeam} />;
}

type CandidateGroup = { title: string | null; matches: number; nodes: OrganizationResource[] };

function groupDuplicates(resources: DuplicateCandidate[]): CandidateGroup[] {
  const groups: CandidateGroup[] = [];
  for (const item of resources) {
    const previous = groups[groups.length - 1];
    if (previous?.title === item.key) {
      previous.nodes.push(item.resource);
    } else {
      groups.push({ title: item.key, matches: item.matches, nodes: [item.resource] });
    }
  }
  return groups;
}

function OrganizeWorkspace({ team }: { team: TeamPublic }) {
  const [view, setView] = useState<"legacy" | "duplicates">("legacy");
  const [matchBy, setMatchBy] = useState<MatchBy>("url");
  const [offset, setOffset] = useState(0);
  const [revision, setRevision] = useState(0);
  const [result, setResult] = useState<{
    key: string;
    groups: CandidateGroup[];
    nextOffset: number | null;
    error?: string;
  } | null>(null);
  const [selectedIds, setSelectedIds] = useState<string[]>([]);
  const [editingIds, setEditingIds] = useState<string[] | null>(null);
  const [notice, setNotice] = useState("");
  const canWrite = team.my_role === "owner" || team.my_role === "admin" || team.my_role === "member";
  const queryKey = JSON.stringify([view, offset, matchBy, revision]);
  const current = result?.key === queryKey ? result : null;
  const rows = current?.groups.flatMap((group) => group.nodes) ?? [];
  const selected = rows.filter((node) => selectedIds.includes(node.id));
  const allSelected = rows.length > 0 && selected.length === rows.length;

  useEffect(() => {
    let cancelled = false;
    async function load() {
      try {
        if (view === "legacy") {
          const page = await organizationApi.legacyLinks(team.id, offset);
          if (!cancelled) setResult({
            key: queryKey, groups: [{ title: null, nodes: page.resources, matches: page.resources.length }], nextOffset: page.next_offset,
          });
        } else {
          const page = await organizationApi.duplicates(team.id, offset, matchBy);
          if (!cancelled) setResult({ key: queryKey, groups: groupDuplicates(page.resources), nextOffset: page.next_offset });
        }
      } catch (err) {
        if (!cancelled) setResult({ key: queryKey, groups: [], nextOffset: null, error: organizationError(err) });
      }
    }
    void load();
    return () => { cancelled = true; };
  }, [team.id, view, offset, matchBy, queryKey]);

  function showPage(next: number) {
    setOffset(next);
    setSelectedIds([]);
  }

  function toggle(id: string) {
    setSelectedIds((old) => old.includes(id) ? old.filter((value) => value !== id) : [...old, id]);
  }

  function applied(affected: number) {
    setNotice(`Updated ${affected} ${affected === 1 ? "resource" : "resources"}.`);
    setEditingIds(null);
    showPage(0);
    setRevision((old) => old + 1);
  }

  return (
    <div className="mx-auto max-w-5xl space-y-5">
      <header>
        <h1 className="text-2xl font-semibold tracking-tight">Organize</h1>
        <p className={`mt-1 ${muted}`}>Review older links and possible duplicates before updating your records.</p>
      </header>
      <div className="flex flex-wrap gap-2" aria-label="Review options">
        <Button type="button" aria-pressed={view === "legacy"} variant={view === "legacy" ? "default" : "outline"}
          onClick={() => { setView("legacy"); showPage(0); setNotice(""); }}>
          Legacy links
        </Button>
        <Button type="button" aria-pressed={view === "duplicates"} variant={view === "duplicates" ? "default" : "outline"}
          onClick={() => { setView("duplicates"); showPage(0); setNotice(""); }}>
          Possible duplicates
        </Button>
      </div>
      {view === "duplicates" ? (
        <div className="flex flex-wrap items-center gap-4">
          <label className="flex items-center gap-2 text-sm font-medium">
            Match by
            <select value={matchBy} onChange={(e) => { setMatchBy(e.target.value as MatchBy); showPage(0); }}
              className="rounded-md border border-[hsl(var(--border))] bg-[hsl(var(--background))] px-3 py-2 text-sm">
              <option value="url">Web address</option>
              <option value="hostname">Hostname</option>
              <option value="name">Name</option>
            </select>
          </label>
          <p className={muted}>Matching records may refer to separate resources. Open each record to compare.</p>
        </div>
      ) : (
        <p className={muted}>These manually tracked Site and Other records have web links. Review which belong in Knowledge.</p>
      )}
      {notice && <p role="status" className="rounded-md bg-[hsl(var(--muted))] p-3 text-sm">{notice}</p>}
      {canWrite && rows.length > 0 && (
        <div className="flex flex-wrap items-center gap-4 rounded-lg border border-[hsl(var(--border))] p-3">
          <label className="flex items-center gap-2 text-sm">
            <input type="checkbox" checked={allSelected}
              ref={(input) => { if (input) input.indeterminate = selected.length > 0 && !allSelected; }}
              onChange={() => setSelectedIds(allSelected ? [] : rows.map((node) => node.id))}
              className="h-4 w-4" />
            Select all on this page
          </label>
          <span className={muted} aria-live="polite">{selected.length} selected</span>
          <Button size="sm" type="button" disabled={selected.length === 0}
            className="ml-auto" onClick={() => setEditingIds(selected.map((node) => node.id))}>
            Organize selected
          </Button>
        </div>
      )}
      {!current && <div className="flex items-center justify-center p-8" role="status" aria-label="Loading candidates"><Spinner /></div>}
      {current?.error && (
        <div role="alert" className="space-y-2 rounded-lg border border-red-300 p-4 text-sm">
          <p>{current.error}</p>
          <Button size="sm" type="button" variant="outline" onClick={() => setRevision((old) => old + 1)}>Retry</Button>
        </div>
      )}
      {current && !current.error && rows.length === 0 && <p className="rounded-lg border border-dashed border-[hsl(var(--border))] p-6 text-center text-sm">
        {offset ? "No candidates on this page." : view === "legacy" ? "No legacy links to review." : "No possible duplicates by this field."}
      </p>}
      {current?.groups.map((group, index) => group.nodes.length ? (
        <section key={group.title ?? "legacy"} aria-labelledby={group.title ? `candidate-group-${index}` : undefined}
          className="overflow-hidden rounded-xl border border-[hsl(var(--border))]">
          {group.title && (
            <header className="flex flex-wrap items-baseline gap-2 bg-[hsl(var(--muted))] px-4 py-3">
              <h2 id={`candidate-group-${index}`} className="min-w-0 break-all font-medium">{group.title}</h2>
              <span className={muted}>{group.matches} matches</span>
            </header>
          )}
          <ul className="divide-y divide-[hsl(var(--border))]">
            {group.nodes.map((node) => <li key={node.id} className="flex items-start gap-3 px-4 py-3">
              {canWrite && <input type="checkbox" checked={selectedIds.includes(node.id)} onChange={() => toggle(node.id)}
                aria-label={`Select ${node.name}${node.hostname ? ` (${node.hostname})` : ""}`} className="mt-1 h-4 w-4 shrink-0" />}
              <div className="min-w-0">
                <Link href={resourceHref(node)} className="break-words text-sm font-medium underline-offset-2 hover:underline">{node.name}</Link>
                <p className={`break-all ${muted}`}>{[node.kind, node.hostname, node.url, node.lifecycle_status].filter(Boolean).join(" · ")}</p>
              </div>
            </li>)}
          </ul>
        </section>
      ) : null)}
      {current && !current.error && (offset > 0 || current.nextOffset !== null) && (
        <nav aria-label="Candidate pages" className="flex items-center gap-3">
          <Button type="button" variant="outline" size="sm" disabled={offset === 0} onClick={() => showPage(Math.max(0, offset - pageSize))}>Previous</Button>
          <span className={muted}>Page {Math.floor(offset / pageSize) + 1}</span>
          <Button type="button" variant="outline" size="sm" disabled={current.nextOffset === null}
            onClick={() => { if (current.nextOffset !== null) showPage(current.nextOffset); }}>Next</Button>
        </nav>
      )}
      {canWrite && editingIds && <OrganizationDialog teamId={team.id} nodeIds={editingIds}
        initialAction={view === "legacy" ? "knowledge" : "tags"} onApplied={applied} onClose={() => setEditingIds(null)} />}
    </div>
  );
}
