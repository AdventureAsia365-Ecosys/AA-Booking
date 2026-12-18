// ui/booking/roleTabs.ts — AA-1432: pure helpers of the "Tabs per role" editor (app/(staff)/roles), tested by
// ui/booking/roleTabs.test.mjs. The API is the authority (422 on an unknown role or tab); these only shape the page.
// No imports (node --test loads this file as it is): the tab order is passed in (lib/rbac.ts TAB_IDS).

/** The list with `tab` switched on or off, in `order` (sidebar order), each tab once; ids not in `order` drop. */
export function setTab(order: readonly string[], tabs: readonly string[], tab: string, on: boolean): string[] {
  const next = new Set(tabs.filter((t) => t !== tab));
  if (on) next.add(tab);
  return order.filter((t) => next.has(t));
}

/** The same tabs, whatever the order. */
export function sameTabs(a: readonly string[], b: readonly string[]): boolean {
  return a.length === b.length && a.every((t) => b.includes(t));
}

/** How many of `tabs` a role really sees: the listed tabs its capabilities also open (`opens(tab)`). */
export function shownCount(tabs: readonly string[], opens: (tab: string) => boolean): number {
  return tabs.filter(opens).length;
}
