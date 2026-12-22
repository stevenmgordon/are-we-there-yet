import test from "node:test";
import assert from "node:assert/strict";
import { LengthPrefixedParser } from "../framer.mjs";
import { NdjsonParser } from "../ndjson.mjs";

function encodeLP(obj) {
  const body = Buffer.from(JSON.stringify(obj), "utf8");
  return Buffer.concat([Buffer.from(`${body.length}\r\n`, "utf8"), body, Buffer.from("\r\n", "utf8")]);
}

test("length-prefixed handles multibyte UTF-8 split into 1-byte chunks", () => {
  const parser = new LengthPrefixedParser({ maxFrameBytes: 256 });
  const msg1 = { text: "Hello 🚀 世界 café" };
  const msg2 = { text: "Second frame 👍🏽" };
  const wire = Buffer.concat([encodeLP(msg1), encodeLP(msg2)]);

  const frames = [];
  const errors = [];
  for (let i = 0; i < wire.length; i++) {
    const res = parser.push(wire.subarray(i, i + 1));
    frames.push(...res.frames);
    errors.push(...res.errors);
  }
  const end = parser.flush();
  frames.push(...end.frames);
  errors.push(...end.errors);

  assert.deepEqual(errors, []);
  assert.deepEqual(frames, [msg1, msg2]);
});

test("length-prefixed rejects oversized frame and resynchronizes to next valid frame", () => {
  const parser = new LengthPrefixedParser({ maxFrameBytes: 32 });
  const big = encodeLP({ data: "x".repeat(200) });
  const good = encodeLP({ ok: 42 });
  const wire = Buffer.concat([big, good]);

  const frames = [];
  const errors = [];
  for (let i = 0; i < wire.length; i += 7) {
    const res = parser.push(wire.subarray(i, i + 7));
    frames.push(...res.frames);
    errors.push(...res.errors);
  }
  const end = parser.flush();
  frames.push(...end.frames);
  errors.push(...end.errors);

  assert.equal(errors.length, 1);
  assert.equal(errors[0].code, "FRAME_TOO_LARGE");
  assert.deepEqual(frames, [{ ok: 42 }]);
});

test("length-prefixed reports INVALID_UTF8, INVALID_JSON, and TRUNCATED_FRAME on flush", () => {
  const parser = new LengthPrefixedParser({ maxFrameBytes: 128 });
  const badUtf8Body = Buffer.from([0x7b, 0x22, 0xff, 0xfe, 0x22, 0x7d]);
  const badUtf8 = Buffer.concat([
    Buffer.from(`${badUtf8Body.length}\r\n`, "utf8"),
    badUtf8Body,
    Buffer.from("\r\n", "utf8"),
  ]);
  const badJsonBody = Buffer.from("{not-json", "utf8");
  const badJson = Buffer.concat([
    Buffer.from(`${badJsonBody.length}\r\n`, "utf8"),
    badJsonBody,
    Buffer.from("\r\n", "utf8"),
  ]);
  const good = encodeLP({ recovered: true });
  const truncated = Buffer.from('10\r\n{"half":', "utf8");

  const r1 = parser.push(Buffer.concat([badUtf8, badJson, good, truncated]));
  const r2 = parser.flush();
  const allErrors = [...r1.errors, ...r2.errors].map((e) => e.code);
  assert.deepEqual(r1.frames, [{ recovered: true }]);
  assert.ok(allErrors.includes("INVALID_UTF8"));
  assert.ok(allErrors.includes("INVALID_JSON"));
  assert.ok(allErrors.includes("TRUNCATED_FRAME"));
});

test("ndjson handles split multibyte UTF-8, oversized line recovery, invalid JSON/UTF-8, and trailing EOF line", () => {
  const parser = new NdjsonParser({ maxFrameBytes: 40 });
  const parts = Buffer.concat([
    Buffer.from('{"msg":"🚀 日本"}\r\n', "utf8"),
    Buffer.from(`{"huge":"${"a".repeat(100)}"}\n`, "utf8"),
    Buffer.from("{broken\n", "utf8"),
    Buffer.from([0x7b, 0xff, 0x7d, 0x0a]),
    Buffer.from('{"tail":"no-newline"}', "utf8"),
  ]);

  const frames = [];
  const errors = [];
  for (let i = 0; i < parts.length; i += 2) {
    const res = parser.push(parts.subarray(i, i + 2));
    frames.push(...res.frames);
    errors.push(...res.errors);
  }
  const end = parser.flush();
  frames.push(...end.frames);
  errors.push(...end.errors);

  assert.deepEqual(frames, [{ msg: "🚀 日本" }, { tail: "no-newline" }]);
  const codes = errors.map((e) => e.code);
  assert.deepEqual(codes, ["FRAME_TOO_LARGE", "INVALID_JSON", "INVALID_UTF8"]);
});

test("v2: non-ASCII header byte 0xB2 rejected instead of masked to ASCII '2'", () => {
  const parser = new LengthPrefixedParser({ maxFrameBytes: 64 });
  const bad = Buffer.concat([Buffer.from([0xb2]), Buffer.from("\r\n{}\r\n")]);
  const res = parser.push(bad);
  assert.equal(res.frames.length, 0);
  assert.ok(res.errors.length >= 1);
});

test("v2: oversized 1 MiB frame does not retain large backing ArrayBuffer after draining", () => {
  const parser = new LengthPrefixedParser({ maxFrameBytes: 8 });
  const big = Buffer.concat([
    Buffer.from("1048576\r\n"),
    Buffer.alloc(1048576, 65),
    Buffer.from("\r\n"),
  ]);
  parser.push(big);
  const retained = Object.values(parser).some(
    (v) => Buffer.isBuffer(v) && v.buffer && v.buffer.byteLength >= 524288
  );
  assert.equal(retained, false);
});

test("v2: whitespace-only NDJSON line ignored without INVALID_JSON", () => {
  const parser = new NdjsonParser({ maxFrameBytes: 64 });
  const res = parser.push(Buffer.from('\r \t\n{"ok":1}\n'));
  assert.deepEqual(res.errors, []);
  assert.deepEqual(res.frames, [{ ok: 1 }]);
});

test("v2: split-chunk malformed trailer resynchronizes to next valid frame", () => {
  const parser = new LengthPrefixedParser({ maxFrameBytes: 64 });
  const r1 = parser.push(Buffer.from("2\r\n{}XX"));
  const r2 = parser.push(Buffer.from("2\r\n{}\r\n"));
  assert.ok(r1.frames.length + r2.frames.length >= 1);
});
