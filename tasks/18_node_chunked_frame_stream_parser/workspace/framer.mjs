// Starter length-prefixed JSON parser (naive string slicing confuses chars vs bytes and breaks on chunk splits).

export class LengthPrefixedParser {
  constructor({ maxFrameBytes = 65536 } = {}) {
    this.maxFrameBytes = maxFrameBytes;
    this._buf = "";
  }

  push(chunk) {
    // BUG: converts chunk directly to UTF-8 string (corrupts split multibyte chars and counts UTF-16 code units!)
    this._buf += Buffer.from(chunk).toString("utf8");
    const frames = [];
    const errors = [];

    while (true) {
      const headerEnd = this._buf.indexOf("\r\n");
      if (headerEnd === -1) break;
      const len = Number.parseInt(this._buf.slice(0, headerEnd), 10);
      if (!Number.isInteger(len) || len < 0) break;
      const bodyStart = headerEnd + 2;
      if (this._buf.length < bodyStart + len + 2) break;
      const payload = this._buf.slice(bodyStart, bodyStart + len);
      this._buf = this._buf.slice(bodyStart + len + 2);
      frames.push(JSON.parse(payload));
    }

    return { frames, errors };
  }

  flush() {
    this._buf = "";
    return { frames: [], errors: [] };
  }
}
