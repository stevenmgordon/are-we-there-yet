import test from "node:test";
import assert from "node:assert/strict";
import { LengthPrefixedParser } from "../framer.mjs";
import { NdjsonParser } from "../ndjson.mjs";

test("basic ASCII length-prefixed and NDJSON parsing", () => {
  const lp = new LengthPrefixedParser();
  const payload = JSON.stringify({ event: "ping", ok: true });
  const wire = Buffer.from(`${Buffer.byteLength(payload)}\r\n${payload}\r\n`, "utf8");
  const r1 = lp.push(wire);
  assert.deepEqual(r1.errors, []);
  assert.deepEqual(r1.frames, [{ event: "ping", ok: true }]);

  const nd = new NdjsonParser();
  const r2 = nd.push(Buffer.from('{"a":1}\n{"b":2}\n', "utf8"));
  assert.deepEqual(r2.errors, []);
  assert.deepEqual(r2.frames, [{ a: 1 }, { b: 2 }]);
});
