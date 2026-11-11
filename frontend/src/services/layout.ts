/** Dependency-free graph layouts used by the React Flow views. */

export interface Point {
  x: number;
  y: number;
}

export interface DagOptions {
  nodeWidth: number;
  nodeHeight: number;
  gapX: number;
  gapY: number;
}

/** Longest-path depth of every node. Edges to unknown nodes are ignored; cycles do not loop forever. */
export function dagDepths(ids: string[], edges: { source: string; target: string }[]): Map<string, number> {
  const known = new Set(ids);
  const parents = new Map<string, string[]>();
  for (const id of ids) parents.set(id, []);
  for (const edge of edges) {
    if (known.has(edge.source) && known.has(edge.target) && edge.source !== edge.target) parents.get(edge.target)!.push(edge.source);
  }
  const depth = new Map<string, number>();
  const visiting = new Set<string>();
  const visit = (id: string): number => {
    const cached = depth.get(id);
    if (cached !== undefined) return cached;
    if (visiting.has(id)) return 0;
    visiting.add(id);
    let value = 0;
    for (const parent of parents.get(id) ?? []) value = Math.max(value, visit(parent) + 1);
    visiting.delete(id);
    depth.set(id, value);
    return value;
  };
  for (const id of ids) visit(id);
  return depth;
}

/**
 * Left-to-right layered layout: column = dependency depth, rows ordered by the mean
 * row of each node's parents so edges cross less. Columns are centred vertically.
 */
export function layoutDag(ids: string[], edges: { source: string; target: string }[], options: DagOptions): Map<string, Point> {
  const depth = dagDepths(ids, edges);
  const layers: string[][] = [];
  for (const id of ids) {
    const d = depth.get(id) ?? 0;
    (layers[d] ??= []).push(id);
  }
  const parents = new Map<string, string[]>();
  for (const edge of edges) {
    if (depth.has(edge.source) && depth.has(edge.target)) {
      const list = parents.get(edge.target) ?? [];
      list.push(edge.source);
      parents.set(edge.target, list);
    }
  }
  const row = new Map<string, number>();
  const positions = new Map<string, Point>();
  const tallest = Math.max(1, ...layers.map((layer) => layer?.length ?? 0));
  const stepY = options.nodeHeight + options.gapY;
  layers.forEach((layer, column) => {
    if (!layer) return;
    const order = layer
      .map((id, index) => {
        const rows = (parents.get(id) ?? []).map((p) => row.get(p)).filter((r): r is number => r !== undefined);
        const bary = rows.length ? rows.reduce((a, b) => a + b, 0) / rows.length : Number.POSITIVE_INFINITY;
        return { id, index, bary };
      })
      .sort((a, b) => (a.bary === b.bary ? a.index - b.index : a.bary - b.bary));
    const offset = ((tallest - order.length) * stepY) / 2;
    order.forEach((entry, index) => {
      const y = offset + index * stepY;
      row.set(entry.id, y / stepY);
      positions.set(entry.id, { x: column * (options.nodeWidth + options.gapX), y });
    });
  });
  return positions;
}

export interface TreeItem {
  id: string;
  parentId: string | null;
}

/**
 * Left-to-right tree: x by depth, leaves stacked top to bottom, parents centred on
 * their children. Items whose parent is missing are treated as roots.
 */
export function layoutTree(items: TreeItem[], options: DagOptions): Map<string, Point> {
  const ids = new Set(items.map((item) => item.id));
  const children = new Map<string, string[]>();
  const roots: string[] = [];
  for (const item of items) {
    if (item.parentId && ids.has(item.parentId) && item.parentId !== item.id) {
      const list = children.get(item.parentId) ?? [];
      list.push(item.id);
      children.set(item.parentId, list);
    } else {
      roots.push(item.id);
    }
  }
  const positions = new Map<string, Point>();
  const stepY = options.nodeHeight + options.gapY;
  let nextLeaf = 0;
  const place = (id: string, depth: number, seen: Set<string>): number => {
    if (seen.has(id)) return nextLeaf * stepY;
    seen.add(id);
    const kids = children.get(id) ?? [];
    let y: number;
    if (!kids.length) {
      y = nextLeaf * stepY;
      nextLeaf += 1;
    } else {
      const ys = kids.map((kid) => place(kid, depth + 1, seen));
      y = (ys[0] + ys[ys.length - 1]) / 2;
    }
    positions.set(id, { x: depth * (options.nodeWidth + options.gapX), y });
    return y;
  };
  const seen = new Set<string>();
  for (const root of roots) place(root, 0, seen);
  return positions;
}
