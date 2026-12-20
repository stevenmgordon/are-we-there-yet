// Starter HTML view (missing HTML escaping and deterministic rank/id sorting).

export function renderBoardHtml(state) {
  const columns = ["todo", "doing", "done"];
  const sections = columns.map((col) => {
    const items = Object.values(state.tasks).filter((t) => t.column === col);
    // BUG: does not sort by (rank, id) and does not escape HTML characters!
    const cards = items
      .map(
        (t) =>
          `<article data-task-id="${t.id}" data-priority="${t.priority}">${t.title}</article>`,
      )
      .join("");
    return `<section data-column="${col}" data-count="${items.length}">${cards}</section>`;
  });
  return `<div class="board">${sections.join("")}</div>`;
}
