// lib/api/roleTabs.ts
// AA-1432 (owner meeting 17/12/2026) — which staff admin tabs each standard role sees (backend app/routers/role_tabs.py,
// app/role_tabs.py; booking.settings row role_tabs). Admin sees every tab and is not edited; the tabs only narrow what
// a role's capabilities open.
//
//   GET /booking/role-tabs   staff.admin: {tabs, roles: {sales, contracting}, listed, configured, updated_at}
//   PUT /booking/role-tabs   staff.admin: {roles: {sales?: [...], contracting?: [...]}}, audited, applies at once
// Errors: 403 (not an admin), 422 unknown_role_or_tab, 503 role_tabs_unavailable (the settings row is missing).

import { bkGet, bkSend } from "./client";
import type { IsoDateTime } from "./types";

/** The two standard roles below admin that the editor sets: "B2B desk" (sales) and "Product & operations". */
export const EDITED_ROLES = ["sales", "contracting"] as const;
export type EditedRole = (typeof EDITED_ROLES)[number];

export interface RoleTabs {
  /** Every known tab id, in sidebar order (lib/rbac.ts TAB_IDS). */
  tabs: string[];
  roles: Record<EditedRole, string[]>;
  /** The roles the stored row lists (a role not listed follows its capabilities only). */
  listed: string[];
  /** False: the settings row is missing (the seed is shown and a save answers 503). */
  configured: boolean;
  updated_at: IsoDateTime | null;
}

export const roleTabsApi = {
  get: () => bkGet<RoleTabs>("role-tabs"),
  put: (roles: Partial<Record<EditedRole, string[]>>) => bkSend<RoleTabs>("role-tabs", { method: "PUT", body: { roles } }),
};
