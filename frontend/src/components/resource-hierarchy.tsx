"use client";

import { useEffect, useState } from "react";
import { api, type NodePublic } from "@/lib/api";
import { loadAllNodePages } from "@/lib/node-table";
import { resourceError } from "@/lib/resources";
import { NodeChildrenTable } from "@/components/node-children-table";
import { Button } from "@/components/ui/button";
import { Spinner } from "@/components/ui/spinner";

export function ResourceHierarchy({ node, onOpen, onEdit }: {
  node: NodePublic;
  onOpen: (node: NodePublic) => void;
  onEdit?: (node: NodePublic) => void;
}) {
  const [attempt, setAttempt] = useState(0);
  const [result, setResult] = useState<{
    attempt: number;
    parent?: NodePublic | null;
    children?: NodePublic[];
    errors: string[];
  }>();
  const current = result?.attempt === attempt ? result : undefined;

  useEffect(() => {
    let cancelled = false;
    Promise.allSettled([
      node.parent_node_id ? api.nodes.get(node.team_id, node.parent_node_id) : Promise.resolve(null),
      loadAllNodePages((page) => api.nodes.list(node.team_id, { ...page, parent_id: node.id }), () => cancelled),
    ]).then(([parent, children]) => {
      if (cancelled) return;
      setResult({
        attempt,
        parent: parent.status === "fulfilled" ? parent.value : undefined,
        children: children.status === "fulfilled" ? children.value : undefined,
        errors: [parent, children].flatMap((value) => value.status === "rejected" ? [resourceError(value.reason)] : []),
      });
    });
    return () => { cancelled = true; };
  }, [node.id, node.team_id, node.parent_node_id, attempt]);

  const parentHint = typeof node.meta.parent_hostname === "string" ? node.meta.parent_hostname : null;
  const parent = current?.parent;
  return (
    <section aria-label="Resource hierarchy" className="space-y-4 rounded-lg border border-[hsl(var(--border))] p-4">
      <h3 className="font-semibold">Hierarchy</h3>
      <div className="flex flex-wrap items-center gap-2 text-sm">
        <span className="font-medium">Parent</span>
        {parent ? <button type="button" className="text-blue-600 hover:underline dark:text-blue-400" onClick={() => onOpen(parent)}>
          {parent.name}
        </button> : node.parent_node_id ? (current ? "Unavailable" : "Loading…") : parentHint ? <span>{parentHint} (suggested)</span> : "None"}
      </div>
      {!current ? <Spinner /> : <>
        {current.errors.length > 0 && <div role="alert" className="space-y-2 text-sm">
          <p>{current.errors.join(" ")}</p>
          <Button type="button" size="sm" variant="outline" onClick={() => setAttempt((n) => n + 1)}>Retry hierarchy</Button>
        </div>}
        {current.children && (current.children.length ? <NodeChildrenTable nodes={current.children} onView={onOpen} onEdit={onEdit} /> : <p className="text-sm text-[hsl(var(--muted-foreground))]">No child resources.</p>)}
      </>}
    </section>
  );
}
