import http from "node:http";
import { CartStore } from "./cart_store.mjs";

export function createCheckoutServer(store = new CartStore()) {
  return http.createServer(async (req, res) => {
    try {
      if (req.method === "GET" && req.url?.startsWith("/stock/")) {
        const sku = decodeURIComponent(req.url.slice("/stock/".length));
        res.writeHead(200, { "content-type": "application/json" });
        res.end(JSON.stringify({ sku, stock: store.getStock(sku) }));
        return;
      }

      if (req.method === "POST" && req.url === "/checkout") {
        const chunks = [];
        for await (const chunk of req) {
          chunks.push(chunk);
        }
        // BUG: raw JSON.parse fails with 500 on malformed JSON, no validation, ignores Idempotency-Key
        const body = JSON.parse(Buffer.concat(chunks).toString("utf8"));
        const order = store.checkout({ sku: body.sku, qty: body.qty });
        res.writeHead(201, { "content-type": "application/json" });
        res.end(JSON.stringify(order));
        return;
      }

      res.writeHead(404, { "content-type": "application/json" });
      res.end(JSON.stringify({ error: "Not found" }));
    } catch (err) {
      res.writeHead(500, { "content-type": "application/json" });
      res.end(JSON.stringify({ error: String(err?.message ?? err) }));
    }
  });
}
