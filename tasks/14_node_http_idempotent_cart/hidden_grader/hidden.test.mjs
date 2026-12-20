import assert from "node:assert/strict";
import test from "node:test";
import { CartStore } from "../cart_store.mjs";
import { createCheckoutServer } from "../server.mjs";

async function withServer(initialStock, fn) {
  const store = new CartStore(initialStock);
  const server = createCheckoutServer(store);
  await new Promise((resolve) => server.listen(0, "127.0.0.1", resolve));
  const { port } = server.address();
  const base = `http://127.0.0.1:${port}`;
  try {
    await fn(base, store);
  } finally {
    server.closeAllConnections?.();
    await new Promise((resolve) => server.close(resolve));
  }
}

test("idempotency key replays original order and rejects conflicting payload", async () => {
  await withServer({ widget: 5 }, async (base, store) => {
    const r1 = await fetch(`${base}/checkout`, {
      method: "POST",
      headers: { "content-type": "application/json", "idempotency-key": "k-1" },
      body: JSON.stringify({ sku: "widget", qty: 2 }),
    });
    assert.equal(r1.status, 201);
    const o1 = await r1.json();

    const r2 = await fetch(`${base}/checkout`, {
      method: "POST",
      headers: { "content-type": "application/json", "idempotency-key": "k-1" },
      body: JSON.stringify({ sku: "widget", qty: 2 }),
    });
    assert.equal(r2.status, 201);
    const o2 = await r2.json();
    assert.deepEqual(o2, o1);
    assert.equal(store.getStock("widget"), 3);

    const conflict = await fetch(`${base}/checkout`, {
      method: "POST",
      headers: { "content-type": "application/json", "idempotency-key": "k-1" },
      body: JSON.stringify({ sku: "widget", qty: 1 }),
    });
    assert.equal(conflict.status, 409);
    assert.equal(store.getStock("widget"), 3);
  });
});

test("insufficient stock returns 409 and never goes negative", async () => {
  await withServer({ widget: 2 }, async (base, store) => {
    const r1 = await fetch(`${base}/checkout`, {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify({ sku: "widget", qty: 3 }),
    });
    assert.equal(r1.status, 409);
    const err = await r1.json();
    assert.ok(typeof err.error === "string" && err.error.length > 0);
    assert.equal(store.getStock("widget"), 2);
  });
});

test("malformed JSON and invalid qty return 400 JSON errors", async () => {
  await withServer({ widget: 5 }, async (base, store) => {
    const badJson = await fetch(`${base}/checkout`, {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: "{not-json",
    });
    assert.equal(badJson.status, 400);
    assert.ok((await badJson.json()).error);

    for (const payload of [
      { sku: "widget", qty: 0 },
      { sku: "widget", qty: -2 },
      { sku: "widget", qty: 1.5 },
      { qty: 1 },
    ]) {
      const res = await fetch(`${base}/checkout`, {
        method: "POST",
        headers: { "content-type": "application/json" },
        body: JSON.stringify(payload),
      });
      assert.equal(res.status, 400);
      assert.ok((await res.json()).error);
    }
    assert.equal(store.getStock("widget"), 5);
  });
});
