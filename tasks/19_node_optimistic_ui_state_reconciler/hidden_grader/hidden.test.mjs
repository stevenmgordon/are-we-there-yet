import test from "node:test";
import assert from "node:assert/strict";
import { BoardStore } from "../store.mjs";
import { renderBoardHtml } from "../dom_view.mjs";

test("rejecting earlier mutation rebases surviving edits without clobbering newer fields or values", () => {
  const store = new BoardStore([
    { id: "t1", title: "Original", column: "todo", priority: 3, rank: 1 },
  ]);

  store.applyOptimistic("m1", "t1", { title: "Bad Draft" });
  store.applyOptimistic("m2", "t1", { priority: 1 });
  store.applyOptimistic("m3", "t1", { title: "Final Good Title" });

  // m1 fails on server: m2 (priority: 1) and m3 (title: "Final Good Title") MUST survive!
  store.rejectMutation("m1");
  const s1 = store.getState();
  assert.equal(s1.tasks.t1.title, "Final Good Title");
  assert.equal(s1.tasks.t1.priority, 1);
  assert.deepEqual(s1.pendingIds, ["m2", "m3"]);

  // Now reject m3 too: title reverts to confirmed server "Original", priority remains 1 from m2!
  store.rejectMutation("m3");
  const s2 = store.getState();
  assert.equal(s2.tasks.t1.title, "Original");
  assert.equal(s2.tasks.t1.priority, 1);
  assert.deepEqual(s2.pendingIds, ["m2"]);
});

test("out-of-order server ACKs respect monotonic serverRevision and preserve pending mutations", () => {
  const store = new BoardStore([
    { id: "t1", title: "V0", column: "todo", priority: 3, rank: 1 },
  ]);

  store.applyOptimistic("m1", "t1", { title: "V1" });
  store.applyOptimistic("m2", "t1", { column: "doing" });
  store.applyOptimistic("m3", "t1", { priority: 1 });

  // m2 ACKs FIRST with revision 2 (includes V1 + doing)
  store.ackMutation(
    "m2",
    { id: "t1", title: "V1", column: "doing", priority: 3, rank: 1 },
    2,
  );
  let state = store.getState();
  assert.equal(state.tasks.t1.column, "doing");
  assert.equal(state.tasks.t1.priority, 1); // m3 still replayed on top!

  // m1 ACKs LATE with stale revision 1 (still has column: "todo") -> MUST NOT overwrite rev 2!
  store.ackMutation(
    "m1",
    { id: "t1", title: "V1", column: "todo", priority: 3, rank: 1 },
    1,
  );
  state = store.getState();
  assert.equal(state.tasks.t1.column, "doing");
  assert.equal(state.tasks.t1.priority, 1);
  assert.deepEqual(state.pendingIds, ["m3"]);
});

test("nested batch() fires subscribers exactly once with consistent derived columnCounts", () => {
  const store = new BoardStore([
    { id: "t1", title: "A", column: "todo", priority: 2, rank: 1 },
    { id: "t2", title: "B", column: "todo", priority: 2, rank: 2 },
  ]);

  const seen = [];
  const unsub = store.subscribe((st) => seen.push(st.columnCounts));

  store.batch(() => {
    store.applyOptimistic("m1", "t1", { column: "doing" });
    store.batch(() => {
      store.applyOptimistic("m2", "t2", { column: "done" });
    });
    assert.equal(seen.length, 0);
  });

  assert.equal(seen.length, 1);
  assert.deepEqual(seen[0], { todo: 0, doing: 1, done: 1 });

  // Empty batch should not notify
  store.batch(() => {});
  assert.equal(seen.length, 1);

  // Batch throwing must restore batch depth so subsequent edits still notify
  assert.throws(() => {
    store.batch(() => {
      throw new Error("boom");
    });
  });
  store.applyOptimistic("m3", "t1", { column: "done" });
  assert.equal(seen.length, 2);
  unsub();
});

test("renderBoardHtml escapes XSS payloads and sorts deterministically by (rank, id)", () => {
  const store = new BoardStore([
    { id: "t-b", title: `<b>"Bob's" & Co</b>`, column: "todo", priority: 2, rank: 1 },
    { id: "t-a", title: `<script>alert('xss')</script>`, column: "todo", priority: 1, rank: 1 },
    { id: "t-0", title: "First", column: "todo", priority: 3, rank: 0 },
  ]);

  const html = renderBoardHtml(store.getState());
  assert.ok(!html.includes("<script>"));
  assert.ok(html.includes("&lt;script&gt;alert(&#39;xss&#39;)&lt;/script&gt;"));
  assert.ok(html.includes("&lt;b&gt;&quot;Bob&#39;s&quot; &amp; Co&lt;/b&gt;"));

  const idx0 = html.indexOf('data-task-id="t-0"');
  const idxA = html.indexOf('data-task-id="t-a"');
  const idxB = html.indexOf('data-task-id="t-b"');
  assert.ok(idx0 !== -1 && idxA !== -1 && idxB !== -1);
  assert.ok(idx0 < idxA && idxA < idxB);
});
