# Optimistic Board State & View Specification

## 1. Data Model
Each task object has:
`{ id: string, title: string, column: "todo" | "doing" | "done", priority: number, rank: number }`

`BoardStore` maintains:
- Confirmed **server state** (`serverTasks: Map<id, Task>`) plus each task's highest confirmed `serverRevision` (integer, initially `0` for seeded tasks).
- Ordered **pending optimistic mutation queue** (`pending: Array<{ mutationId, taskId, patch }>`).
- **Effective UI state** (`getState()`): computed deterministically as `serverTasks` with every queued pending mutation's `patch` replayed in FIFO submission order!
  - `getState()` returns:
    - `tasks`: plain object map `{ [taskId]: Task }` (defensive copy, never exposing mutable internal objects).
    - `columnCounts`: `{ todo: number, doing: number, done: number }` matching the effective `tasks`!
    - `pendingIds`: array of currently pending `mutationId` strings in submission order.

## 2. Optimistic Mutations & Reconciliation
- `applyOptimistic(mutationId, taskId, patch)`:
  - Reject unknown `taskId` or duplicate active `mutationId` with an `Error`.
  - Append `{ mutationId, taskId, patch: { ...patch } }` to the pending queue, recompute effective state, and notify subscribers (unless inside `batch()`).
- `ackMutation(mutationId, serverTask, serverRevision)`:
  - Remove `mutationId` from the pending queue (if still present; unknown/already-settled `mutationId` is a safe no-op for the queue, though server revision fencing still applies if `serverTask` is provided).
  - **Monotonic revision fencing**: update `serverTasks[serverTask.id]` ONLY IF `serverRevision > currentServerRevision[serverTask.id]`. If `serverRevision <= currentServerRevision[serverTask.id]`, ignore the stale server snapshot (do NOT overwrite newer confirmed state!).
  - Recompute effective state by replaying any remaining pending mutations on top of the updated `serverTasks`!
    - Example: User submits M1 (`{ title: "A" }`) and M2 (`{ priority: 1 }`). M1 ACKs with `{ title: "A", priority: 3 }` at rev 1 -> effective state replays M2 on top, so effective `priority` stays `1`!
  - Notify subscribers once.
- `rejectMutation(mutationId)`:
  - Remove ONLY `mutationId` from the pending queue (no-op if not present).
  - Recompute effective state by replaying all OTHER surviving pending mutations in order onto `serverTasks`!
  - Example: Server has `{ title: "Orig", priority: 3 }`. User submits M1 (`{ title: "Bad" }`), M2 (`{ priority: 1 }`), M3 (`{ title: "Good" }`). When M1 is rejected, effective state MUST have `{ title: "Good", priority: 1 }` (neither M2 nor M3 is lost!).
  - Notify subscribers once.

## 3. Glitch-Free Batching (`batch(fn)`) & Subscriptions (`subscribe(listener)`)
- `subscribe(listener)` registers a callback `listener(state)` and returns an `unsubscribe()` function.
- `batch(fn)` executes `fn()` (supporting nested `batch()` calls cleanly!) while suppressing intermediate subscriber notifications.
- When the outermost `batch(fn)` finishes (even if `fn` throws, restore batch depth in `finally`), if ANY state-changing operation occurred during the batch, notify subscribers **exactly once** with the final consistent `getState()`. If no mutations occurred, do not fire subscribers.

## 4. XSS-Safe Deterministic HTML View (`renderBoardHtml(state)` in `dom_view.mjs`)
- Renders the three columns in fixed order: `todo`, `doing`, `done`.
- Within each column, sort tasks deterministically by `(rank ascending, id ascending)`.
- Escape HTML special characters in task `title` and `id`: `&` -> `&amp;`, `<` -> `&lt;`, `>` -> `&gt;`, `"` -> `&quot;`, `'` -> `&#39;`.
- Render format:
  - Each column wrapped in `<section data-column="<col>" data-count="<count>">...</section>`
  - Each task card inside its column: `<article data-task-id="<escaped_id>" data-priority="<priority>"><escaped_title></article>`
