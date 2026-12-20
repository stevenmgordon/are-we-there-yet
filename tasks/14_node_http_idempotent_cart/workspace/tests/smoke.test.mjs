import assert from "node:assert/strict";
import test from "node:test";
import { CartStore } from "../cart_store.mjs";
import { createCheckoutServer } from "../server.mjs";

test("happy path checkout decrements stock", async () => {
  const store = new CartStore({ widget: 5 });
  const server = createCheckoutServer(store);
  await new Promise((resolve) => server.listen(0, "127.0.0.1", resolve));
  const { port } = server.address();

  try {
    const res = await fetch(`http://127.0.0.1:${port}/checkout`, {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify({ sku: "widget", qty: 2 }),
    });
    assert.equal(res.status, 201);
    const body = await res.json();
    assert.equal(body.sku, "widget");
    assert.equal(body.qty, 2);
    assert.equal(store.getStock("widget"), 3);
  } finally {
    server.closeAllConnections?.();
    await new Promise((resolve) => server.close(resolve));
  }
});
