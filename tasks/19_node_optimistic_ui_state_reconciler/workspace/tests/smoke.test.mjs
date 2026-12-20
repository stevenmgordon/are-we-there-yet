import test from "node:test";
import assert from "node:assert/strict";
import { BoardStore } from "../store.mjs";
import { renderBoardHtml } from "../dom_view.mjs";

test("basic optimistic update and single-task render", () => {
  const store = new BoardStore([
    { id: "t1", title: "Ship MVP", column: "todo", priority: 2, rank: 1 },
  ]);
  store.applyOptimistic("m1", "t1", { column: "doing" });
  const state = store.getState();
  assert.equal(state.tasks.t1.column, "doing");
  assert.deepEqual(state.columnCounts, { todo: 0, doing: 1, done: 0 });
  const html = renderBoardHtml(state);
  assert.ok(html.includes("Ship MVP"));
});
