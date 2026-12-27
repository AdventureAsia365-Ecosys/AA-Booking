"use client";
// app/(staff)/settings/page.tsx — Settings (W1, UI spec §4.4; Figma SETTINGS, SETTINGS-1 as preferences).
// Tabs in the URL (?tab=): General | Sign-in & security | Notifications. Figma's two-column layout: a left column with
// the section title + description, a card on the right.
//   General       — profile read-only from the staff session (CIS owns name, e-mail and password: O1, so
//                   there is no password form and no photo upload), appearance (theme, per browser), and the
//                   commercial values in force, read-only (S280: quote validity from the pricing policy
//                   GET /booking/pricing/policy, deposit from the agency payment terms; the booking.settings
//                   rows deposit_pct and quote_validity_days are retired since bk-056).
//   Sign-in & security (AA-996; replaces Figma SETTINGS-2 "change password" and RESET PASSWORD) — how this person
//                   signs in (company e-mail code through the Cognito staff sign-in; Booking holds no password, O1),
//                   the facts of the current session from GET /api/auth/session (signed in at, session end), last
//                   seen in Booking, and "Manage staff & invites in CIS ↗" (CIS → Platform → Staff; admins only,
//                   staff.admin: other roles cannot open that CIS page). No MFA claim beyond the facts: staff sign in
//                   with the e-mail code only (WORKFORCE MFA is break-glass only, ADR 0006).
//   Notifications — per-type bell toggles, GET/PUT /booking/staff/me/preferences (Figma's duplicate list tab
//                   becomes preferences, shell C-9).

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Lock, LogOut, Monitor, Moon, Sun } from "lucide-react";
import { useRouter } from "next/navigation";
import { ApiError, api } from "@/lib/api/client";
import Link from "next/link";
import { agencyBillingApi } from "@/lib/api/agencyBilling";
import { policyParamsApi, type PolicyParam } from "@/lib/api/policyParams";
import { CIS_STAFF_PATH } from "@/lib/config";
import { cisRoleLabel } from "@/lib/rbac";
import type { SessionFacts } from "@/lib/sessionFacts";
import type { StaffPreferences } from "@/lib/api/types";
import {
  Button,
  EmptyState,
  ErrorState,
  ManagedInCisLink,
  NOTIFICATION_TYPE_LABEL,
  NotificationIcon,
  PageFrame,
  SegmentedControl,
  SkeletonBar,
  Switch,
  Tabs,
  DateText,
  staffDisplay,
  useCan,
  useStaff,
  useThemeChoice,
  useToast,
  useUrlFilters,
  type ThemeChoice,
  signOut,
} from "@/ui";
import { LIST_TABS } from "@/ui/booking/listTabs";
import { WorkqueueSwitch } from "@/app/(staff)/_parts/WorkqueueSwitch";
import { retryUnlessClientError } from "@/ui/booking/QueryProvider";
import { useBookingFormat } from "@/ui/local/useBookingFormat";
import { useLang, useSetLang, useT } from "@/ui/core/useI18n";
import { LANGS, LANG_LABEL } from "@/ui/core/i18n";
import { useTx } from "@/ui/local/useTx";
import { MSG } from "./page.messages";

const TABS = [
  { key: "general", label: "General" },
  { key: "security", label: "Sign-in & security" },
  { key: "notifications", label: "Notifications" },
];

const THEMES: { key: ThemeChoice; label: string; icon: React.ReactNode }[] = [
  { key: "light", label: "Light", icon: <Sun size={15} /> },
  { key: "dark", label: "Dark", icon: <Moon size={15} /> },
  { key: "system", label: "System", icon: <Monitor size={15} /> },
];

/** What each bell type means, for the preference rows (backend STAFF_NOTIFICATION_TYPES). */
const TYPE_HELP: Record<string, string> = {
  "trip_case.new_inquiry": "A customer sent an inquiry from TripPlanner, or staff opened a new case.",
  "trip_case.assigned": "A trip case was assigned to you.",
  "trip_case.status_changed": "A case you work on moved to another status.",
  "proposal.approved": "A customer approved a proposal version.",
  // AA-996 (Figma audit): every preference row has a help line.
  "tour.retired": "A CIS tour used by an open case or a trip plan left the catalog.",
  "tour.reinstated": "A CIS tour that had left the catalog is served again.",
  "b2b.on_request": "A confirmed partner booking has lines the B2B desk must accept or decline.",
};

function isForbidden(e: unknown): boolean {
  return e instanceof ApiError && e.status === 403;
}

export default function SettingsPage() {
  const tr = useT(MSG);
  const tx = useTx();
  const { get, set } = useUrlFilters();
  const tab = TABS.find((t) => t.key === get("tab"))?.key ?? "general";
  return (
    <PageFrame title={tr("Settings")} description={tr("Your profile, how Booking looks for you, and what you are notified about.")}>
      <Tabs
        {...LIST_TABS}
        ariaLabel={tx("Saved filters")}
        tabs={TABS.map(({ key, label }) => ({ key, label: tx(label) }))}
        active={tab}
        onChange={(key) => set("tab", key === TABS[0].key ? null : key)}
      />
      {tab === "general" ? <GeneralTab /> : tab === "security" ? <SecurityTab /> : <NotificationsTab />}
    </PageFrame>
  );
}

/** Figma two-column settings block: title + description left (≈ 300 px), the card right; stacks on phones. */
function Block({ title, description, actions, children }: { title: string; description: string; actions?: React.ReactNode; children: React.ReactNode }) {
  const tx = useTx();
  return (
    <section className="grid gap-4 lg:grid-cols-[300px_minmax(0,1fr)] lg:gap-8">
      <div>
        <h2 className="text-type-body font-semibold text-ink">{tx(title)}</h2>
        <p className="mt-1 text-type-small text-muted">{tx(description)}</p>
        {actions && <div className="mt-3">{actions}</div>}
      </div>
      <div className="min-w-0 rounded-lg border border-line bg-card p-5 sm:p-6">{children}</div>
    </section>
  );
}

function ReadOnlyField({ label, help, children }: { label: string; help?: React.ReactNode; children: React.ReactNode }) {
  const tr = useT(MSG);
  const tx = useTx();
  // min-w-0: a grid item defaults to its min-content width, which made the one-line value push the card 40 px past a
  // 390 px phone (layout check, S254); the value truncates instead (full text in the field on wider screens).
  return (
    <div className="flex min-w-0 flex-col gap-1.5">
      <span className="text-type-small font-medium text-ink">{tx(label)}</span>
      <span
        aria-readonly="true"
        className="flex min-h-11 items-center justify-between gap-2 rounded-md border border-line bg-panel px-3 text-type-small text-body"
      >
        <span className="min-w-0 truncate">{children}</span>
        <Lock size={14} className="shrink-0 text-muted2" aria-label={tr("Read-only")} />
      </span>
      {help && <span className="text-xs text-muted">{help}</span>}
    </div>
  );
}

function GeneralTab() {
  const tr = useT(MSG);
  const tx = useTx();
  const staff = useStaff();
  const { name, roleLabel } = staffDisplay(staff);
  const [theme, setTheme] = useThemeChoice();
  const lang = useLang();
  const setLang = useSetLang();
  // S280: the commercial values come from the pricing policy (pricing_policy.read: every role that prices or bills).
  // A role outside it (content creators) does not see the block, rather than an access error on its own settings.
  const canReadPolicy = useCan("pricing_policy.read");
  const canWorkqueue = useCan("workqueue.approve"); // AA-1389: the cross-app counts switch (admin only)
  return (
    <div className="flex flex-col gap-8">
      <Block
        title={tr("Profile information")}
        description={tr("You sign in with a code sent to your company e-mail (no password). Your name and e-mail are managed in CIS.")}
        actions={<ManagedInCisLink label={tr("Manage in CIS")} />}
      >
        <div className="grid gap-4 sm:grid-cols-2">
          {/* AA-996: a company sign-in carries no CIS role claim; the field is left out rather than shown empty. */}
          <div className={staff.cis_role ? "" : "sm:col-span-2"}>
            <ReadOnlyField label={tr("Name")}>{name}</ReadOnlyField>
          </div>
          {staff.cis_role && <ReadOnlyField label={tr("CIS role")}>{tx(cisRoleLabel(staff.cis_role))}</ReadOnlyField>}
          <div className="sm:col-span-2">
            <ReadOnlyField label={tr("E-mail address")} help={tr("Change your e-mail in CIS; Booking copies it at sign-in.")}>
              {staff.email ?? "—"}
            </ReadOnlyField>
          </div>
          <div className="sm:col-span-2">
            <ReadOnlyField label={tr("Booking role")} help={tr("Set by a Booking admin on the Staff page.")}>
              {tx(roleLabel)}
            </ReadOnlyField>
          </div>
        </div>
      </Block>

      <Block title={tr("Appearance")} description={tr("Applies to this browser only.")}>
        <SegmentedControl
          appearance="chips"
          label={tr("Theme")}
          options={THEMES.map((t) => ({
            value: t.key,
            label: (
              <>
                {t.icon} {tx(t.label)}
              </>
            ),
          }))}
          value={theme}
          onChange={setTheme}
        />
        {/* AA-1128 (B5): the UI language, the same choice as the top bar switch (cookie bk_lang); the only place to
            change it on a phone, where the top bar has no room for the switch. */}
        <div className="mt-4">
          <SegmentedControl
            appearance="chips"
            label={tr("Language")}
            options={LANGS.map((l) => ({ value: l, label: LANG_LABEL[l].name }))}
            value={lang}
            onChange={setLang}
          />
        </div>
      </Block>

      {canReadPolicy && (
        <Block
          title={tr("Commercial defaults")}
          description={tr("The values in force today that every quote and agency invoice uses. Read-only here: they change on Pricing › Policy and Agency billing › Settings, with a second person's approval where the page asks for it.")}
        >
          <CommercialDefaults />
        </Block>
      )}
      {canWorkqueue && <WorkqueueSwitch />}
    </div>
  );
}

async function fetchSessionFacts(): Promise<SessionFacts> {
  const res = await fetch("/api/auth/session", { cache: "no-store" });
  if (!res.ok && res.status !== 401) throw new Error(`Session facts unavailable (HTTP ${res.status})`);
  return (await res.json()) as SessionFacts;
}

const SIGN_IN_METHOD: Record<SessionFacts["kind"], string> = {
  company_email: "Company e-mail, one-time code",
  cis_password: "CIS password (legacy bridge)",
  none: "Not signed in",
};

function epoch(value: number | null): Date | null {
  return value == null ? null : new Date(value * 1000);
}

function SecurityTab() {
  const tr = useT(MSG);
  const tx = useTx();
  const staff = useStaff();
  // CIS → Platform → Staff is for admins; other roles would land on a CIS access-denied page.
  const canManageStaff = useCan("staff.admin");
  const router = useRouter();
  const facts = useQuery({ queryKey: ["auth", "session"], queryFn: fetchSessionFacts, staleTime: 60_000, retry: 1 });
  const f = facts.data;
  return (
    <div className="flex flex-col gap-8">
      <Block
        title={tr("Sign-in method")}
        description={tr("Booking never stores a password. Staff sign in with their company e-mail on the Adventure Asia staff sign-in page, which sends a one-time code.")}
      >
        <div className="grid gap-4">
          <ReadOnlyField
            label={tr("How you sign in")}
            help={
              f?.kind === "cis_password"
                ? tr("This session still uses the old CIS password bridge. Sign out and choose the company e-mail sign-in.")
                : tr("Each sign-in sends a fresh code to your company mailbox; there is no Booking password to change or reset.")
            }
          >
            {facts.isLoading ? "…" : SIGN_IN_METHOD[f?.kind ?? "none"]}
          </ReadOnlyField>
          <ReadOnlyField
            label={tr("Extra verification (MFA)")}
            help={tr("Staff sign in with a single code sent to the company mailbox; there is no app-based second factor. Booking never sees the code.")}
          >
            {tr("None: the one-time e-mail code is the sign-in factor")}
          </ReadOnlyField>
        </div>
      </Block>

      <Block
        title={tr("This session")}
        description={tr("Your access renews by itself every few minutes until the session ends; then you sign in again.")}
        actions={
          <Button variant="ghost" onClick={() => void signOut(router)}>
            <LogOut size={14} /> {tr("Sign out")}
          </Button>
        }
      >
        {facts.isError ? (
          <ErrorState message={tx((facts.error as Error).message)} onRetry={() => facts.refetch()} />
        ) : (
          <div className="grid gap-4 sm:grid-cols-2">
            <ReadOnlyField label={tr("Signed in")}>{f ? <DateText value={epoch(f.signed_in_at)} withTime /> : "…"}</ReadOnlyField>
            <ReadOnlyField label={tr("Session ends")}>{f ? <DateText value={epoch(f.session_ends_at)} withTime /> : "…"}</ReadOnlyField>
            <ReadOnlyField label={tr("Last seen in Booking")} help={tr("Updated at most every 5 minutes.")}>
              <DateText value={staff.last_seen_at} withTime />
            </ReadOnlyField>
            <ReadOnlyField
              label={tr("Access")}
              help={staff.preview_viewer ? tr("Preview host: this session can read but not change anything.") : undefined}
            >
              {staff.preview_viewer ? tr("Read-only (preview)") : tr("Full, by your Booking role")}
            </ReadOnlyField>
          </div>
        )}
      </Block>

      <Block
        title={tr("Staff accounts and invites")}
        description={tr("Accounts, invitations, Booking roles and lost access are handled in CIS → Platform → Staff, by an owner or admin.")}
        actions={canManageStaff ? <ManagedInCisLink path={CIS_STAFF_PATH} label={tr("Manage staff & invites in CIS")} /> : undefined}
      >
        {canManageStaff ? (
          <p className="text-type-small text-body">
            {tr("To invite a colleague, give someone a Booking role or take access away, open CIS → Platform → Staff. The person appears on Booking's Staff page after their first sign-in here. Lost access to your mailbox? Ask an admin to check your account in CIS.")}
          </p>
        ) : (
          <p className="text-type-small text-body">
            {tr("Ask a Booking admin to invite a colleague, change a Booking role or restore access. The person appears on Booking's Staff page after their first sign-in here.")}
          </p>
        )}
      </Block>
    </div>
  );
}

function CommercialDefaults() {
  const tr = useT(MSG);
  const tx = useTx();
  // S280 (AA-1096 settings UI audit): the values in force, not the retired booking.settings rows (bk-056): quote
  // validity is the pricing policy parameter (Pricing › Policy), deposits come from the agency payment terms.
  const q = useQuery({
    queryKey: ["pricing", "policy"],
    queryFn: () => policyParamsApi.list(),
    staleTime: 10 * 60_000,
    retry: retryUnlessClientError,
  });
  if (q.isLoading) {
    return (
      <div className="flex flex-col gap-4" aria-busy="true">
        <SkeletonBar h={44} />
        <SkeletonBar h={44} />
      </div>
    );
  }
  if (isForbidden(q.error)) {
    return <EmptyState icon={<Lock size={24} />} title={tr("You do not have access to these values")} />;
  }
  if (q.isError) return <ErrorState message={tx((q.error as Error).message)} onRetry={() => q.refetch()} />;
  return <PolicyRows items={q.data!.items} />;
}

function PolicyRows({ items }: { items: PolicyParam[] }) {
  const tr = useT(MSG);
  const { formatDay } = useBookingFormat();
  const canBilling = useCan("agency_billing.read");
  const validity = items.find((i) => i.key === "quote_validity_days");
  const festive = items.find((i) => i.key === "quote_validity_festive_days");
  const terms = useQuery({
    queryKey: ["agency-billing", "terms"],
    queryFn: agencyBillingApi.terms,
    enabled: canBilling,
    retry: retryUnlessClientError,
  });
  const defaults = terms.data?.items.find((t) => !t.party_tenant_id);
  const days = (p: PolicyParam | undefined) => (typeof p?.current?.value === "number" ? tr("{0} days", p.current.value) : tr("Not set"));
  const range = validity?.minimum && validity?.maximum ? tr(" Allowed {0}–{1} days.", validity.minimum, validity.maximum) : "";
  return (
    <div className="grid gap-4">
      <ReadOnlyField
        label={tr("Quote validity")}
        help={
          <>
            {tr("How long a sent quote can be approved at its price; {0} when it touches a festive period.{1}", days(festive), range)}{" "}
            <Link href="/pricing/policy?q=quote_validity" className="font-semibold text-accent-deep hover:underline">
              {tr("Change it on Pricing › Policy")}
            </Link>
          </>
        }
      >
        {validity?.current ? tr("{0} after sending (since {1})", days(validity), formatDay(validity.current.effective_from)) : tr("No value in force")}
      </ReadOnlyField>
      <ReadOnlyField
        label={tr("Deposit on confirmation")}
        help={
          <>
            {tr("Each agency's payment terms, else the default terms (a tour may have its own).")}{" "}
            {canBilling && (
              <Link href="/agency-billing?tab=settings" className="font-semibold text-accent-deep hover:underline">
                {tr("Agency billing › Settings")}
              </Link>
            )}
          </>
        }
      >
        {defaults ? tr("Default {0}% of the agency price", Number((Number(defaults.deposit_pct) * 100).toFixed(2))) : tr("Set by the agency payment terms")}
      </ReadOnlyField>
    </div>
  );
}

function NotificationsTab() {
  const tr = useT(MSG);
  const tx = useTx();
  const toast = useToast();
  const qc = useQueryClient();
  const key = ["staff", "me", "preferences"];
  const prefs = useQuery({
    queryKey: key,
    queryFn: api.staff.preferences,
    retry: retryUnlessClientError,
  });
  const save = useMutation({
    mutationFn: (notify: Record<string, boolean>) => api.staff.setPreferences(notify),
    onMutate: async (notify) => {
      await qc.cancelQueries({ queryKey: key });
      const prev = qc.getQueryData<StaffPreferences>(key);
      qc.setQueryData<StaffPreferences>(key, (old) => ({ notify: { ...(old?.notify ?? {}), ...notify } }));
      return { prev };
    },
    onSuccess: (data) => {
      qc.setQueryData(key, data);
      toast.success(tr("Notification preferences saved"));
    },
    onError: (e, _v, ctx) => {
      if (ctx?.prev) qc.setQueryData(key, ctx.prev);
      toast.error((e as Error).message);
    },
  });
  const entries = Object.entries(prefs.data?.notify ?? {});

  return (
    <Block
      title={tr("Bell notifications")}
      description={tr("Choose what appears on your bell and on the Notifications page. In-app only: Booking sends no e-mail yet.")}
    >
      {prefs.isLoading ? (
        <div className="flex flex-col gap-3" aria-busy="true">
          {[0, 1, 2, 3].map((i) => (
            <SkeletonBar key={i} h={60} r={8} />
          ))}
        </div>
      ) : isForbidden(prefs.error) ? (
        <EmptyState icon={<Lock size={24} />} title={tr("You do not have access to preferences")} />
      ) : prefs.isError ? (
        <ErrorState message={tx((prefs.error as Error).message)} onRetry={() => prefs.refetch()} />
      ) : entries.length === 0 ? (
        <EmptyState title={tr("No notification types yet")} description={tr("Booking has no bell notifications to configure.")} />
      ) : (
        <ul className="flex flex-col gap-2">
          {entries.map(([type, on]) => {
            const label = NOTIFICATION_TYPE_LABEL[type] ?? type;
            return (
              <li key={type} className="flex items-center gap-3 rounded-md bg-panel px-4 py-3">
                <NotificationIcon type={type} read={!on} size={32} />
                <div className="min-w-0 flex-1">
                  <p className="text-type-body font-medium text-ink">{tx(label)}</p>
                  {TYPE_HELP[type] && <p className="mt-0.5 text-xs text-muted">{tx(TYPE_HELP[type])}</p>}
                </div>
                <Switch label={tx(label)} checked={on} disabled={save.isPending} onChange={(next) => save.mutate({ [type]: next })} />
              </li>
            );
          })}
        </ul>
      )}
    </Block>
  );
}
