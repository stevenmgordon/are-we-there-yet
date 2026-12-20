# Telemetry Wire Protocol Specification

All parsers accept arbitrary `Buffer` or `Uint8Array` chunks via `push(chunk)` and signal EOF via `flush()`.
Both `push(chunk)` and `flush()` return `{ frames: object[], errors: Array<{ code: string, message: string }> }`.

## 1. Length-Prefixed JSON Framer (`LengthPrefixedParser` in `framer.mjs`)
Wire format per frame:
```
<byte_length>\r\n<utf8_json_payload>\r\n
```
Where:
- `<byte_length>` is a non-negative base-10 ASCII integer representing the EXACT **UTF-8 byte length** of `<utf8_json_payload>` (NOT JavaScript UTF-16 string `.length`!).
- Constructor: `new LengthPrefixedParser({ maxFrameBytes = 65536 })`.
- Chunks may split anywhere—including mid-header, mid-`\r\n`, or mid-multibyte UTF-8 sequence (e.g. 1-byte chunks).

### Error Handling & Resynchronization
- **Oversized frame (`byte_length > maxFrameBytes`)**:
  - Do NOT buffer the oversized payload in memory.
  - Emit error `{ code: "FRAME_TOO_LARGE", message: ... }` and drain/skip the exact `byte_length + 2` payload+CRLF bytes across incoming chunks, then seamlessly resume parsing the next frame!
- **Invalid UTF-8 bytes** inside a frame payload:
  - Must validate UTF-8 strictly (`new TextDecoder("utf-8", { fatal: true })`).
  - Emit `{ code: "INVALID_UTF8", message: ... }` and continue parsing subsequent frames.
- **Invalid JSON** inside a valid UTF-8 frame:
  - Emit `{ code: "INVALID_JSON", message: ... }` and continue parsing subsequent frames.
- **Invalid header or missing trailing `\r\n`**:
  - Emit `{ code: "INVALID_HEADER", message: ... }` (or `"INVALID_FRAME"`) cleanly.
- **EOF (`flush()`)**:
  - If leftover unparsed bytes remain in the buffer (partial header, partial payload, or mid-skip oversized frame), clear internal state and emit `{ code: "TRUNCATED_FRAME", message: ... }`.
  - If cleanly aligned on a frame boundary, emit no errors.

## 2. NDJSON Stream Parser (`NdjsonParser` in `ndjson.mjs`)
- Constructor: `new NdjsonParser({ maxFrameBytes = 65536 })`.
- Records are delimited by `\n` (optional `\r` before `\n` must be stripped cleanly). Blank/whitespace-only lines are ignored.
- Chunks may split inside multibyte UTF-8 sequences; bytes must be buffered per line (never calling `.toString("utf8")` on raw chunks before line delimiting!).
- **Oversized line (byte length before `\n` exceeds `maxFrameBytes`)**:
  - Emit `{ code: "FRAME_TOO_LARGE", message: ... }` once for that line, discard all remaining bytes up to and including the next `\n`, and resume cleanly on the following line!
- **Invalid UTF-8 line**: emit `{ code: "INVALID_UTF8", message: ... }` and continue.
- **Invalid JSON line**: emit `{ code: "INVALID_JSON", message: ... }` and continue.
- **EOF (`flush()`)**:
  - If a non-empty trailing record remains without a final `\n`, parse it as a final record (applying the same UTF-8, `maxFrameBytes`, and JSON rules) and clear internal state!
