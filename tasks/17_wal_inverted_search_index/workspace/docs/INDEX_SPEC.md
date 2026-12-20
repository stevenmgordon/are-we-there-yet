# WAL-Backed Inverted Search Index Specification

## 1. Tokenization (`tokenizer.py`)
- Normalize input text using Unicode `NFKC` followed by `.casefold()`.
- Extract contiguous alphanumeric tokens (`[a-z0-9]+` after NFKC+casefold, or Unicode `\w+` excluding underscores—specifically `re.findall(r"[^\W_]+", normalized)`).
- Return tokens in exact positional order (`0, 1, 2, ...`).

## 2. Write-Ahead Log (`wal.py`) & Crash Recovery
- Each WAL entry is stored as a single newline-delimited JSON line:
  `{"op": "upsert", "doc_id": "...", "text": "..."}` or `{"op": "delete", "doc_id": "..."}` accompanied by a SHA-256 checksum field (`"sha256"`) over the canonical payload (or verified on replay).
- Existing legacy/plain entries without `"sha256"` (if any) must still load cleanly if valid JSON with `"op"` and `"doc_id"`.
- **Torn-tail recovery on open**:
  - Read WAL line by line from the start.
  - Stop at the first line that is truncated (missing newline or invalid JSON), has a corrupted checksum, or lacks required fields (`op`, `doc_id`, and `text` for `upsert`).
  - Truncate the WAL file cleanly back to the end of the last valid record so future appends never collide with garbage bytes, while preserving every valid prefix record!
- **Atomic Compaction (`index.compact()`)**:
  - Rewrite the WAL to contain ONLY the minimal set of `"upsert"` records for currently live (non-deleted) documents (sorted deterministically by `doc_id`), written via temp-file + `os.replace()` so a crash cannot leave a half-written WAL.
  - Deleted documents must NOT reappear after compaction and reopen; re-inserting a previously deleted `doc_id` must succeed cleanly.

## 3. Inverted Index & Exact Maintenance (`index.py`)
- `upsert(doc_id, text)`:
  - If `doc_id` already exists, completely remove all previous term postings for `doc_id` before indexing the new text (zero ghost postings!).
  - Store positional lists (`list[int]`) for each `(term, doc_id)`.
- `delete(doc_id)`:
  - Remove `doc_id` and all of its postings completely; deleting a non-existent `doc_id` is a safe no-op.
- `doc_count` property: returns the exact number of currently live documents.
- `doc_freq(term)` method: returns the exact number of live documents containing `term` (tokenized/normalized the same way; `0` if absent). Must never go negative or retain counts from deleted/overwritten docs.

## 4. Query Semantics
- `search(query, limit=10) -> list[str]`:
  - Supports mixed plain terms AND quoted exact phrases (e.g., `'distributed "leader election" timeout'`).
  - All plain terms AND all quoted phrases in the query must match (AND semantics).
  - A quoted phrase matches a document ONLY if its tokenized words appear **contiguously and in exact order** in the document (`pos[i+1] == pos[i] + 1`).
  - Empty query (no valid tokens) returns `[]`.
  - Score matching documents by deterministic TF-IDF sum over all query tokens (plain + phrase tokens):
    `tf = count_in_doc`, `idf = math.log((1 + doc_count) / (1 + df)) + 1.0`, `score = sum(tf * idf)`.
  - Order results by `(-round(score, 9), doc_id_ascending)` and return at most `limit` `doc_id`s.
