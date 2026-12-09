const assert = require("node:assert/strict");
const { readFileSync } = require("node:fs");
const { test } = require("node:test");
const vm = require("node:vm");
const ts = require("typescript");

const source = ts.transpileModule(readFileSync(`${__dirname}/../src/lib/inventory-rows.ts`, "utf8"), {
  compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 },
}).outputText;
const context = vm.createContext({ exports: {} });
vm.runInContext(source, context);
const { visibleRows, visibleInventoryNodes, retainedInventorySelection } = context.exports;
const ids = (rows) => Array.from(visibleInventoryNodes(rows), ({ id }) => id);

test("visible selection excludes cached descendants of collapsed parents and child paging controls", () => {
  const roots = [{ id: "parent" }, { id: "other" }];
  const children = {
    parent: { nodes: [{ id: "child" }], next: 40, loading: false },
    child: { nodes: [{ id: "grandchild" }], next: null, loading: false },
  };
  const expanded = new Set(["parent", "child"]);
  const opened = visibleRows(roots, expanded, children);
  assert.deepEqual(ids(opened), ["parent", "child", "grandchild", "other"]);
  assert.equal(opened.length, 5);

  expanded.delete("parent");
  const collapsed = visibleRows(roots, expanded, children);
  const selected = retainedInventorySelection(new Set(ids(opened)), collapsed);
  assert.deepEqual(ids(collapsed), ["parent", "other"]);
  assert.deepEqual([...selected], ["parent", "other"]);
});
