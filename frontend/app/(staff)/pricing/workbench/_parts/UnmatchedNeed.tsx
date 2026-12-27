"use client";
// app/(staff)/pricing/workbench/_parts/UnmatchedNeed.tsx — AA-1259 (S300 audit J-05): a need of a day the CIS itinerary
// names but no Booking hotel or service matches ("No match"). Before, the row linked to /suppliers/new and to the
// hotels or services list, so staff left the tour and lost the day (+4 clicks and a page change per need). Now it is
// resolved in place: "Choose existing" searches the active room types (a hotel night) or services
// (GET /booking/supply/options, the proposal builder's SupplyPicker kept to one kind), "Create hotel" / "Create
// service" opens a small sheet in the row (CreateSupplySheet.tsx). Either way the item joins the tour's set on the
// drawer's Save, like an accepted suggestion, and Undo takes it back before that. A supplier that does not exist yet
// still needs its own page (a new supplier waits for a second person to activate it): that link opens a new tab, so
// the drawer stays open. Create is offered only to a holder of supply.write and supplier.activate (canCreateInDrawer):
// a maker's new record starts inactive and could not join the tour, so other roles keep Choose existing and a line
// says why.
// AA-1484: Cancel, "Choose existing" and the create button itself close the sheet, so they ask while it holds something
// typed; the drawer around it hears it too (onChanged) and asks on its own ways to close.

import { useState } from "react";
import Link from "next/link";
import { useIsMutating } from "@tanstack/react-query";
import { Undo2 } from "lucide-react";
import type { SuggestionNeed } from "@/lib/api/priceWorkbench";
import { canCreateInDrawer, optionKindFor } from "@/ui/booking/priceWorkbench";
import { Button, Pill, useStaff, useT, useUnsavedClose } from "@/ui";
import { useReportChanged } from "@/ui/booking/useChanged";
import { SupplyPicker } from "../../../cases/[code]/proposals/[n]/SupplyPicker";
import { CreateHotelSheet, CreateServiceSheet, SHEET_WRITE, type CreatedItem } from "./CreateSupplySheet";
import { M, type MessageKey } from "./messages";

type Mode = "pick" | "create" | null;

function NeedLine({ need }: { need: SuggestionNeed }) {
  const t = useT(M);
  const detail = need.keywords.length ? ` (${need.keywords.join(", ")})` : need.place ? ` (${need.place})` : "";
  return (
    <span className="min-w-0 break-words">
      {t(`kind_${need.kind}` as MessageKey) as string}
      {detail}
    </span>
  );
}

function Resolved({ need, item, canEdit, onUndo }: { need: SuggestionNeed; item: CreatedItem; canEdit: boolean; onUndo: () => void }) {
  const t = useT(M);
  return (
    <div className="flex min-w-0 flex-wrap items-center gap-2 text-xs text-body" data-testid="need-resolved">
      <Pill tone="success">{t("needAdded")}</Pill>
      <NeedLine need={need} />
      <span className="min-w-0 break-words font-medium text-ink">{item.label}</span>
      {canEdit && (
        <Button size="sm" variant="ghost" onClick={onUndo}>
          <Undo2 size={13} /> {t("needUndo")}
        </Button>
      )}
    </div>
  );
}

function Actions({ hotel, canCreate, mode, onMode }: { hotel: boolean; canCreate: boolean; mode: Mode; onMode: (m: Mode) => void }) {
  const t = useT(M);
  return (
    <span className="flex flex-wrap items-center gap-2">
      <Button size="sm" variant={mode === "pick" ? "secondary" : "ghost"} aria-pressed={mode === "pick"} onClick={() => onMode(mode === "pick" ? null : "pick")}>
        {t("needChoose")}
      </Button>
      {canCreate && (
        <Button size="sm" variant={mode === "create" ? "secondary" : "ghost"} aria-pressed={mode === "create"} onClick={() => onMode(mode === "create" ? null : "create")}>
          {hotel ? t("needCreateHotel") : t("needCreateService")}
        </Button>
      )}
      <Link href="/suppliers/new" target="_blank" rel="noopener" className="font-semibold text-accent-deep hover:underline">
        {t("needNewSupplier")}
      </Link>
    </span>
  );
}

/** The open panel of a need: the picker (Choose existing) or the create sheet (only with both rights). */
function NeedPanel({
  need,
  mode,
  canCreate,
  tourCountry,
  onMode,
  onUseExisting,
  onDone,
  onChanged,
}: {
  need: SuggestionNeed;
  mode: Mode;
  canCreate: boolean;
  tourCountry: string | null | undefined;
  onMode: (m: Mode) => void;
  /** The answer to "this hotel is already in Booking": to the picker, with no question. */
  onUseExisting: () => void;
  onDone: (item: CreatedItem) => void;
  onChanged: (changed: boolean) => void;
}) {
  const t = useT(M);
  const kind = optionKindFor(need.kind);
  if (mode === "pick") {
    return (
      <SupplyPicker
        kind={kind}
        placeholder={kind === "room_type" ? t("needPickHotel") : t("needPickService")}
        autoFocus
        onPick={(o) => onDone({ kind: o.kind, id: o.id, label: `${o.code} ${o.label}` })}
      />
    );
  }
  if (mode !== "create" || !canCreate) return null;
  return kind === "room_type" ? (
    <CreateHotelSheet tourCountry={tourCountry} onCreated={onDone} onCancel={() => onMode(null)} onUseExisting={onUseExisting} onChanged={onChanged} />
  ) : (
    <CreateServiceSheet needKind={need.kind} tourCountry={tourCountry} onCreated={onDone} onCancel={() => onMode(null)} onChanged={onChanged} />
  );
}

export function UnmatchedNeed({
  need,
  tourCountry,
  canEdit,
  resolved,
  onResolve,
  onChanged,
}: {
  need: SuggestionNeed;
  /** The tour's country name (the suggestions answer it), to prefill a new hotel or service. */
  tourCountry: string | null | undefined;
  canEdit: boolean;
  resolved: CreatedItem | null;
  onResolve: (item: CreatedItem | null) => void;
  /** Stable: whether the open sheet holds something not created yet. */
  onChanged: (changed: boolean) => void;
}) {
  const t = useT(M);
  const [mode, setMode] = useState<Mode>(null);
  const [changed, setChanged] = useState(false);
  useReportChanged(changed, onChanged);
  const { ifClean, unsavedDialog } = useUnsavedClose(changed);
  const creating = useIsMutating({ mutationKey: SHEET_WRITE }) > 0;
  const canCreate = canCreateInDrawer(useStaff().permissions);
  const hotel = optionKindFor(need.kind) === "room_type";
  if (resolved) return <Resolved need={need} item={resolved} canEdit={canEdit} onUndo={() => onResolve(null)} />;
  const switchMode = (next: Mode) => {
    if (!creating) ifClean(() => setMode(next));
  };
  const done = (item: CreatedItem) => {
    setMode(null);
    onResolve(item);
  };
  return (
    <div className="flex min-w-0 flex-col gap-2" data-testid="need-unmatched">
      <div className="flex min-w-0 flex-wrap items-center gap-2 text-xs text-body">
        <Pill tone="warning">{t("compUnmatched")}</Pill>
        <NeedLine need={need} />
        {canEdit && <Actions hotel={hotel} canCreate={canCreate} mode={mode} onMode={switchMode} />}
      </div>
      {canEdit && !canCreate && (
        <p className="text-xs text-muted" data-testid="need-create-right">
          {hotel ? t("needCreateRightHotel") : t("needCreateRightService")}
        </p>
      )}
      <NeedPanel
        need={need}
        mode={mode}
        canCreate={canCreate}
        tourCountry={tourCountry}
        onMode={switchMode}
        onUseExisting={() => setMode("pick")}
        onDone={done}
        onChanged={setChanged}
      />
      {unsavedDialog}
    </div>
  );
}
