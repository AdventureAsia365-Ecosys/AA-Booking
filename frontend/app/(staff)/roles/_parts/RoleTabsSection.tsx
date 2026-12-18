"use client";
// app/(staff)/roles/_parts/RoleTabsSection.tsx — Admin → Roles → "Tabs per role" (AA-1432, owner meeting 17/12/2026).
// Each standard role sees only the tabs its work needs; nothing else is shown (not folded into "More"). Admin sees every
// tab and is not edited; an administrator ticks the tabs of "B2B desk" (sales) and "Product & operations"
// (contracting). A tab the role's capabilities do not open stays hidden whatever is ticked, so it shows locked here.
// GET / PUT /booking/role-tabs (staff.admin; audited, applies at once; people see it on their next page load).

import { useMemo, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import type { ColumnDef } from "@tanstack/react-table";
import { ApiError } from "@/lib/api/client";
import { EDITED_ROLES, roleTabsApi, type EditedRole, type RoleTabs } from "@/lib/api/roleTabs";
import type { BuiltInRole, StaffRoles } from "@/lib/api/staffRoles";
import { TAB_IDS, canSeePage, roleName } from "@/lib/rbac";
import { Button, Checkbox, DataTable, Pill, Section, useToast } from "@/ui";
import { sameTabs, setTab, shownCount } from "@/ui/booking/roleTabs";
import { useT } from "@/ui/core/useI18n";
import { NAV_GROUPS, hrefPath } from "@/ui/local/nav";
import { useTx } from "@/ui/local/useTx";
import { MSG } from "./RoleTabsSection.messages";

interface TabRow {
  id: string;
  label: string;
  group: string;
}

/** The tabs in sidebar order with their sidebar name and group (ui/local/nav.tsx). */
function tabRows(): TabRow[] {
  const byPath = new Map<string, { label: string; group: string }>();
  for (const g of NAV_GROUPS) for (const e of g.items) byPath.set(hrefPath(e.href), { label: e.label, group: g.label });
  return TAB_IDS.map((id) => ({ id, ...(byPath.get(`/${id}`) ?? { label: id, group: "" }) }));
}

type Draft = Record<EditedRole, string[]>;

export function RoleTabsSection({ data, loading }: { data: StaffRoles | undefined; loading: boolean }) {
  const t = useT(MSG);
  const q = useQuery({ queryKey: ["role-tabs"], queryFn: () => roleTabsApi.get() });
  const saved = q.data;
  const [draft, setDraft] = useState<Draft | null>(null);
  const current: Draft | null = draft ?? saved?.roles ?? null;
  const opens = useOpens(data?.builtin);
  const save = useSave(() => setDraft(null));
  const columns = useColumns(current, opens, (role, tab, on) => {
    if (current) setDraft({ ...current, [role]: setTab(TAB_IDS, current[role], tab, on) });
  }, save.isPending);
  return (
    <Section
      title={t("Tabs per role")}
      description={t(
        "Each person holds one standard role and sees only the tabs ticked for it; other tabs are not shown and their links are refused. Admin sees every tab. Locked boxes are pages the role's permissions do not open.",
      )}
      actions={
        <SaveActions
          dirty={isDirty(draft, saved)}
          busy={save.isPending}
          onUndo={() => setDraft(null)}
          onSave={() => current && save.mutate(current)}
        />
      }
    >
      <Summary current={current} saved={saved} opens={opens} />
      <DataTable<TabRow>
        searchable={false}
        tableId="role-tabs"
        data={tabRows()}
        columns={columns}
        getRowId={(r) => r.id}
        loading={loading || q.isLoading}
        error={errorText(q.error)}
      />
    </Section>
  );
}

type Opens = (role: string, tab: string) => boolean;

/** Do a role's capabilities (the built-in matrix the Roles API lists) open the tab's page? */
function useOpens(builtin: BuiltInRole[] | undefined): Opens {
  const caps = useMemo(() => new Map((builtin ?? []).map((r) => [r.code, r.capabilities])), [builtin]);
  return (role, tab) => canSeePage(caps.get(role) ?? [], `/${tab}`);
}

function isDirty(draft: Draft | null, saved: RoleTabs | undefined): boolean {
  return !!draft && !!saved && EDITED_ROLES.some((r) => !sameTabs(draft[r], saved.roles[r]));
}

function errorText(e: unknown): string | null {
  if (!e) return null;
  return e instanceof Error ? e.message : String(e);
}

function SaveActions(props: { dirty: boolean; busy: boolean; onUndo: () => void; onSave: () => void }) {
  const t = useT(MSG);
  const off = !props.dirty || props.busy;
  return (
    <div className="flex gap-2">
      <Button variant="ghost" disabled={off} onClick={props.onUndo}>
        {t("Undo changes")}
      </Button>
      <Button variant="primary" disabled={off} onClick={props.onSave}>
        {t("Save tabs")}
      </Button>
    </div>
  );
}

/** How many tabs each edited role really sees, and a note while the row is not stored yet. */
function Summary({ current, saved, opens }: { current: Draft | null; saved: RoleTabs | undefined; opens: Opens }) {
  const t = useT(MSG);
  const tx = useTx();
  return (
    <div data-testid="role-tabs-summary" className="mb-2 flex flex-wrap gap-2 text-sm text-body">
      {EDITED_ROLES.map((r) =>
        current ? (
          <Pill key={r} tone="neutral">
            {t("{0}: {1} tabs", tx(roleName(r)), shownCount(current[r], (tab) => opens(r, tab)))}
          </Pill>
        ) : null,
      )}
      {saved?.configured === false ? <Pill tone="warning">{t("Default tabs (not saved yet)")}</Pill> : null}
    </div>
  );
}

function useColumns(
  current: Draft | null,
  opens: Opens,
  onToggle: (role: EditedRole, tab: string, on: boolean) => void,
  busy: boolean,
): ColumnDef<TabRow, unknown>[] {
  const t = useT(MSG);
  const tx = useTx();
  const roleColumn = (role: EditedRole): ColumnDef<TabRow, unknown> => ({
    id: role,
    header: tx(roleName(role)),
    cell: ({ row }) => {
      const tab = row.original.id;
      const locked = !opens(role, tab);
      const name = `${tx(roleName(role))}: ${tx(row.original.label)}`;
      return (
        <span title={locked ? t("Not in this role's permissions") : undefined}>
          <Checkbox
            aria-label={name}
            data-testid={`role-tab-${role}-${tab}`}
            checked={!locked && !!current?.[role].includes(tab)}
            disabled={locked || busy || !current}
            onChange={(e) => onToggle(role, tab, e.target.checked)}
          />
        </span>
      );
    },
  });
  return [
    {
      id: "tab",
      header: t("Tab"),
      cell: ({ row }) => (
        <span className="text-ink">
          <span className="font-semibold">{tx(row.original.label)}</span>
          <span className="ml-2 text-xs text-muted">{tx(row.original.group)}</span>
        </span>
      ),
    },
    { id: "admin", header: tx(roleName("admin")), cell: () => <Pill tone="success">{t("Always")}</Pill> },
    ...EDITED_ROLES.map(roleColumn),
  ];
}

function useSave(onDone: () => void) {
  const t = useT(MSG);
  const toast = useToast();
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (draft: Draft) => roleTabsApi.put(draft),
    onSuccess: (data: RoleTabs) => {
      qc.setQueryData(["role-tabs"], data);
      onDone();
      toast.success(t("Tabs saved. People see them on their next page load."));
    },
    onError: (e) => {
      const unavailable = e instanceof ApiError && e.status === 503;
      toast.error(unavailable ? t("Tabs cannot be saved yet: the setting is not installed.") : e instanceof Error ? e.message : t("Something went wrong"));
    },
  });
}
