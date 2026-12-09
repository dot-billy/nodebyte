import type { BrowseNode } from "@/lib/api";

export type ChildrenPage = {
  nodes: BrowseNode[];
  next: number | null;
  loading: boolean;
  error?: string;
};

type InventoryRow = { node: BrowseNode; depth: number } | { parent: BrowseNode; depth: number; page: ChildrenPage };

export function visibleRows(
  nodes: BrowseNode[],
  expanded: Set<string>,
  children: Record<string, ChildrenPage>,
  depth = 0,
  seen = new Set<string>(),
): InventoryRow[] {
  const rows: InventoryRow[] = [];
  for (const node of nodes) {
    if (seen.has(node.id)) continue;
    seen.add(node.id);
    rows.push({ node, depth });
    const page = expanded.has(node.id) ? children[node.id] : undefined;
    if (!page) continue;
    rows.push(...visibleRows(page.nodes, expanded, children, depth + 1, seen));
    if (page.loading || page.error || page.next !== null) {
      rows.push({ parent: node, depth: depth + 1, page });
    }
  }
  return rows;
}

export function visibleInventoryNodes(rows: InventoryRow[]) {
  return rows.flatMap((row) => "node" in row ? [row.node] : []);
}

export function retainedInventorySelection(selection: Set<string>, rows: InventoryRow[]) {
  const visibleIds = new Set(visibleInventoryNodes(rows).map(({ id }) => id));
  return new Set([...selection].filter((id) => visibleIds.has(id)));
}
