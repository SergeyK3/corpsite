import type { MemoSummary } from "./memoApi.client";

export type AccessibleMemoChain = { root: MemoSummary; memos: MemoSummary[] };

function sentTime(memo: MemoSummary): number {
  return Date.parse(memo.submitted_at || memo.created_at) || 0;
}

/** Group only records already returned by the access-filtered list endpoint. */
export function groupAccessibleMemos(items: MemoSummary[]): AccessibleMemoChain[] {
  const byId = new Map(items.map(item => [item.id, item]));
  const groups = new Map<number, AccessibleMemoChain>();
  for (const item of items) {
    let root = item;
    const seen = new Set<number>([item.id]);
    while (root.parent_memo_id && byId.has(root.parent_memo_id) && !seen.has(root.parent_memo_id)) {
      seen.add(root.parent_memo_id);
      root = byId.get(root.parent_memo_id)!;
    }
    const group = groups.get(root.id) || { root, memos: [] };
    group.memos.push(item);
    groups.set(root.id, group);
  }
  return [...groups.values()]
    .map(group => ({
      ...group,
      memos: group.memos.sort((a, b) =>
        a.id === group.root.id ? -1 : b.id === group.root.id ? 1
          : sentTime(a) - sentTime(b) || a.id - b.id),
    }))
    .sort((a, b) => sentTime(b.root) - sentTime(a.root) || b.root.id - a.root.id);
}

export function memoMatchesQuery(memo: MemoSummary, normalizedQuery: string): boolean {
  return `${memo.subject} ${memo.author_name} ${memo.recipient_name}`
    .toLocaleLowerCase("ru-RU").includes(normalizedQuery);
}
