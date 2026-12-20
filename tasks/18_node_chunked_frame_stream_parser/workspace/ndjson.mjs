// Starter NDJSON parser (naive string buffering corrupts split UTF-8, drops trailing line on flush, no maxFrameBytes).

export class NdjsonParser {
  constructor({ maxFrameBytes = 65536 } = {}) {
    this.maxFrameBytes = maxFrameBytes;
    this._buf = "";
  }

  push(chunk) {
    this._buf += Buffer.from(chunk).toString("utf8");
    const frames = [];
    const errors = [];
    const lines = this._buf.split("\n");
    this._buf = lines.pop() ?? "";
    for (const raw of lines) {
      const trimmed = raw.trim();
      if (!trimmed) continue;
      frames.push(JSON.parse(trimmed));
    }
    return { frames, errors };
  }

  flush() {
    // BUG: drops trailing line on EOF!
    this._buf = "";
    return { frames: [], errors: [] };
  }
}
