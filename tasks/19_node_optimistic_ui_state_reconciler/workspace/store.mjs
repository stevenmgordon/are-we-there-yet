// Starter BoardStore (naive snapshot rollback clobbers newer edits, no revision fencing, unbatched notify).

export class BoardStore {
  constructor(initialTasks = []) {
    this._tasks = {};
    this._snapshots = new Map();
    this._pending = [];
    this._listeners = new Set();
    for (const t of initialTasks) {
      this._tasks[t.id] = { ...t };
    }
  }

  getState() {
    const counts = { todo: 0, doing: 0, done: 0 };
    const tasksCopy = {};
    for (const [id, t] of Object.entries(this._tasks)) {
      tasksCopy[id] = { ...t };
      counts[t.column] = (counts[t.column] ?? 0) + 1;
    }
    return {
      tasks: tasksCopy,
      columnCounts: counts,
      pendingIds: [...this._pending],
    };
  }

  subscribe(listener) {
    this._listeners.add(listener);
    return () => this._listeners.delete(listener);
  }

  _notify() {
    const state = this.getState();
    for (const listener of this._listeners) {
      listener(state);
    }
  }

  batch(fn) {
    // BUG: executes fn without deferring notifications!
    return fn();
  }

  applyOptimistic(mutationId, taskId, patch) {
    if (!this._tasks[taskId]) {
      throw new Error(`Unknown task: ${taskId}`);
    }
    // BUG: saves full task snapshot; rolling back wipes subsequent edits!
    this._snapshots.set(mutationId, { taskId, prev: { ...this._tasks[taskId] } });
    this._tasks[taskId] = { ...this._tasks[taskId], ...patch };
    this._pending.push(mutationId);
    this._notify();
  }

  ackMutation(mutationId, serverTask, _serverRevision) {
    // BUG: ignores serverRevision and overwrites newer optimistic edits!
    this._pending = this._pending.filter((id) => id !== mutationId);
    this._snapshots.delete(mutationId);
    if (serverTask) {
      this._tasks[serverTask.id] = { ...serverTask };
    }
    this._notify();
  }

  rejectMutation(mutationId) {
    this._pending = this._pending.filter((id) => id !== mutationId);
    const snap = this._snapshots.get(mutationId);
    this._snapshots.delete(mutationId);
    if (snap) {
      this._tasks[snap.taskId] = snap.prev;
    }
    this._notify();
  }
}
