import { describe, expect, it } from "vitest";
import { dagDepths, layoutDag, layoutTree } from "./layout";

const OPTIONS = { nodeWidth: 100, nodeHeight: 40, gapX: 20, gapY: 10 };

describe("dagDepths", () => {
  it("uses the longest path to each node", () => {
    const depth = dagDepths(["a", "b", "c", "d"], [{ source: "a", target: "b" }, { source: "b", target: "c" }, { source: "a", target: "c" }, { source: "a", target: "d" }]);
    expect([depth.get("a"), depth.get("b"), depth.get("c"), depth.get("d")]).toEqual([0, 1, 2, 1]);
  });

  it("ignores unknown nodes and survives cycles", () => {
    const depth = dagDepths(["a", "b"], [{ source: "x", target: "a" }, { source: "a", target: "b" }, { source: "b", target: "a" }]);
    expect(depth.size).toBe(2);
  });
});

describe("layoutDag", () => {
  it("places columns by depth without overlaps", () => {
    const pos = layoutDag(["a", "b", "c"], [{ source: "a", target: "b" }, { source: "a", target: "c" }], OPTIONS);
    expect(pos.get("a")!.x).toBe(0);
    expect(pos.get("b")!.x).toBe(120);
    expect(pos.get("c")!.x).toBe(120);
    expect(Math.abs(pos.get("b")!.y - pos.get("c")!.y)).toBe(50);
  });
});

describe("layoutTree", () => {
  it("centres a parent on its children and treats orphans as roots", () => {
    const pos = layoutTree([{ id: "root", parentId: null }, { id: "k1", parentId: "root" }, { id: "k2", parentId: "root" }, { id: "lost", parentId: "missing" }], OPTIONS);
    expect(pos.get("root")).toEqual({ x: 0, y: 25 });
    expect(pos.get("k1")).toEqual({ x: 120, y: 0 });
    expect(pos.get("k2")).toEqual({ x: 120, y: 50 });
    expect(pos.get("lost")).toEqual({ x: 0, y: 100 });
  });
});
