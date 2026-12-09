"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import { Server, Users, Activity, Tag, Clock } from "lucide-react";

import { useAuth } from "@/lib/auth";
import { api, type NodePublic, type NodeStats } from "@/lib/api";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Button } from "@/components/ui/button";
import { Badge } from "@/components/ui/badge";
import { resourceHref } from "@/lib/resources";

export default function DashboardPage() {
  const { activeTeam, user } = useAuth();
  const [recent, setRecent] = useState<{ teamId: string; items: NodePublic[] }>();
  const [summary, setSummary] = useState<{ teamId: string; stats: NodeStats }>();
  const [failedTeam, setFailedTeam] = useState<string>();
  const teamId = activeTeam?.id;
  const nodes = recent?.teamId === teamId ? recent?.items ?? [] : [];
  const stats = summary?.teamId === teamId ? summary?.stats : undefined;

  useEffect(() => {
    if (!teamId) return;
    let cancelled = false;
    api.nodes.stats(teamId, { scope: "inventory", lifecycle_status: ["active"] }).then(
      (value) => { if (!cancelled) setSummary({ teamId, stats: value }); },
      () => { if (!cancelled) setFailedTeam(teamId); },
    );
    api.nodes.list(teamId, { scope: "inventory", lifecycle_status: ["active"], limit: 5 }).then(
      (items) => { if (!cancelled) setRecent({ teamId, items }); },
      () => { if (!cancelled) setFailedTeam(teamId); },
    );
    return () => { cancelled = true; };
  }, [teamId]);

  const byKind = stats?.by_kind ?? {};
  const kindItems = [
    { kind: "device", label: "Devices" },
    { kind: "site", label: "Sites" },
    { kind: "service", label: "Services" },
    { kind: "cluster", label: "Clusters" },
    { kind: "namespace", label: "Namespaces" },
    { kind: "workload", label: "Workloads" },
    { kind: "ingress", label: "Ingresses" },
    { kind: "other", label: "Other" },
  ];

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-semibold tracking-tight">
          Welcome back{user?.full_name ? `, ${user.full_name}` : ""}
        </h1>
        <p className="text-sm text-[hsl(var(--muted-foreground))]">
          {activeTeam ? `Team: ${activeTeam.name}` : "Select a team to get started."}
        </p>
      </div>

      {teamId && failedTeam === teamId && <p role="alert" className="text-sm">Some inventory information could not be loaded.</p>}
      <div className="grid gap-4 sm:grid-cols-3">
        <Card>
          <CardHeader className="flex flex-row items-center justify-between pb-2">
            <CardTitle className="text-sm font-medium">Active inventory</CardTitle>
            <Server className="h-4 w-4 text-[hsl(var(--muted-foreground))]" />
          </CardHeader>
          <CardContent>
            <div className="text-2xl font-bold">{stats?.total ?? "—"}</div>
            {stats && (
              <div className="mt-2 flex flex-wrap gap-1.5">
                {kindItems.map((k) => (
                  <Link key={k.kind} href={`/dashboard/inventory?kind=${k.kind}`}>
                    <Badge variant="secondary" className="text-xs">{k.label} ({byKind[k.kind] ?? 0})</Badge>
                  </Link>
                ))}
              </div>
            )}
          </CardContent>
        </Card>
        <Card>
          <CardHeader className="flex flex-row items-center justify-between pb-2">
            <CardTitle className="text-sm font-medium">Team</CardTitle>
            <Users className="h-4 w-4 text-[hsl(var(--muted-foreground))]" />
          </CardHeader>
          <CardContent>
            <div className="text-2xl font-bold">{activeTeam?.name ?? "—"}</div>
          </CardContent>
        </Card>
        <Card>
          <CardHeader className="flex flex-row items-center justify-between pb-2">
            <CardTitle className="text-sm font-medium">Activity</CardTitle>
            <Clock className="h-4 w-4 text-[hsl(var(--muted-foreground))]" />
          </CardHeader>
          <CardContent>
            {stats ? (
              <div className="space-y-1 text-sm">
                <div className="flex items-center justify-between">
                  <span className="text-[hsl(var(--muted-foreground))]">Seen (24h)</span>
                  <span className="font-medium">{stats.last_seen.last_24h}</span>
                </div>
                <div className="flex items-center justify-between">
                  <span className="text-[hsl(var(--muted-foreground))]">Seen (7d)</span>
                  <span className="font-medium">{stats.last_seen.last_7d}</span>
                </div>
                <div className="flex items-center justify-between">
                  <span className="text-[hsl(var(--muted-foreground))]">Seen (30d)</span>
                  <span className="font-medium">{stats.last_seen.last_30d}</span>
                </div>
                <div className="flex items-center justify-between">
                  <span className="text-[hsl(var(--muted-foreground))]">Never seen</span>
                  <span className="font-medium">{stats.last_seen.never}</span>
                </div>
              </div>
            ) : (
              <div className="text-sm text-[hsl(var(--muted-foreground))]">—</div>
            )}
          </CardContent>
        </Card>
      </div>

      {stats && (
        <div className="grid gap-4 lg:grid-cols-3">
          <Card>
            <CardHeader className="flex flex-row items-center justify-between pb-2">
              <CardTitle className="text-sm font-medium">Top tags</CardTitle>
              <Tag className="h-4 w-4 text-[hsl(var(--muted-foreground))]" />
            </CardHeader>
            <CardContent>
              {stats.top_tags.length === 0 ? (
                <div className="text-sm text-[hsl(var(--muted-foreground))]">No tags yet.</div>
              ) : (
                <div className="flex flex-wrap gap-2">
                  {stats.top_tags.map((t) => (
                    <Link key={t.tag} href={`/dashboard/inventory?tags=${encodeURIComponent(t.tag)}`}>
                      <Badge variant="outline" className="text-xs">
                        {t.tag} <span className="ml-1 text-[hsl(var(--muted-foreground))]">({t.count})</span>
                      </Badge>
                    </Link>
                  ))}
                </div>
              )}
            </CardContent>
          </Card>
          <Card>
            <CardHeader className="flex flex-row items-center justify-between pb-2">
              <CardTitle className="text-sm font-medium">IP footprint</CardTitle>
              <Server className="h-4 w-4 text-[hsl(var(--muted-foreground))]" />
            </CardHeader>
            <CardContent>
              <div className="flex flex-wrap gap-2">
                <Badge variant="secondary" className="text-xs">
                  IPv4 nodes: {stats.ip_family_nodes.inet ?? 0}
                </Badge>
                <Badge variant="secondary" className="text-xs">
                  IPv6 nodes: {stats.ip_family_nodes.inet6 ?? 0}
                </Badge>
              </div>

              <div className="mt-3 space-y-1">
                {stats.ip_segments.length === 0 ? (
                  <div className="text-sm text-[hsl(var(--muted-foreground))]">No IP metadata yet.</div>
                ) : (
                  <div className="overflow-hidden rounded-md border border-[hsl(var(--border))]">
                    <table className="w-full text-sm">
                      <tbody>
                        {stats.ip_segments.map((s) => (
                          <tr key={s.segment} className="border-b border-[hsl(var(--border))] last:border-0">
                            <td className="px-3 py-2 font-medium">{s.segment}</td>
                            <td className="px-3 py-2 text-right text-[hsl(var(--muted-foreground))]">
                              {s.node_count} node{s.node_count !== 1 ? "s" : ""} · {s.address_count} addr
                            </td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                )}
              </div>
            </CardContent>
          </Card>
          <Card>
            <CardHeader className="flex flex-row items-center justify-between pb-2">
              <CardTitle className="text-sm font-medium">Status</CardTitle>
              <Activity className="h-4 w-4 text-[hsl(var(--muted-foreground))]" />
            </CardHeader>
            <CardContent>
              <div className="mt-3">
                <Button asChild variant="outline" size="sm">
                  <Link href="/dashboard/inventory">Explore inventory</Link>
                </Button>
              </div>
            </CardContent>
          </Card>
        </div>
      )}

      <div className="flex items-center justify-between">
        <h2 className="text-lg font-semibold">Recent inventory</h2>
        <Button asChild variant="outline" size="sm">
          <Link href="/dashboard/inventory">View all</Link>
        </Button>
      </div>

      {recent?.teamId !== teamId ? (
        <p className="text-sm text-[hsl(var(--muted-foreground))]">{failedTeam === teamId && teamId ? "Recent inventory is unavailable." : teamId ? "Loading recent inventory…" : "Choose a team to see recent inventory."}</p>
      ) : nodes.length === 0 ? (
        <Card>
          <CardContent className="py-10 text-center">
            <p className="text-sm text-[hsl(var(--muted-foreground))]">No active inventory resources.</p>
            <Button asChild className="mt-4">
              <Link href="/dashboard/inventory">Go to Inventory</Link>
            </Button>
          </CardContent>
        </Card>
      ) : (
        <div className="space-y-2">
          {nodes.map((n) => (
            <Card key={n.id}>
              <CardContent className="flex items-center gap-4 py-3">
                <Server className="h-5 w-5 shrink-0 text-[hsl(var(--muted-foreground))]" />
                <div className="min-w-0 flex-1">
                  <Link className="block truncate font-medium hover:underline" href={resourceHref(n)}>{n.name}</Link>
                  <div className="truncate text-xs text-[hsl(var(--muted-foreground))]">
                    {[n.hostname, n.ip, n.url].filter(Boolean).join(" · ") || n.kind}
                  </div>
                </div>
              </CardContent>
            </Card>
          ))}
        </div>
      )}
    </div>
  );
}
