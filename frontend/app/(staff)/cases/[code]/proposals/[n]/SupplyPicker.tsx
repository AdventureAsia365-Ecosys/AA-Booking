"use client";
// app/(staff)/cases/[code]/proposals/[n]/SupplyPicker.tsx — typeahead over the active hotel room types and services a
// proposal item can book (AA-823; GET /booking/supply/options). Booking stores only the id; the API fills the item's
// net from the supplier rate in force when it is saved without a cost line.
// AA-1259: also the "Choose existing" picker of Price setup's hotels and services drawer: `kind` keeps it to room
// types or to services, `placeholder` says what to type, `autoFocus` puts the caret in it when it opens.

import { useId, useRef, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { supplyApi, type SupplyOption } from "@/lib/api/supply";
import { Input, ListButton } from "@/ui";
import { useT } from "@/ui/core/useI18n";
import { useTx } from "@/ui/local/useTx";
import { MSG } from "./SupplyPicker.messages";

const inputCls = "w-full";

function OptionList({
  id,
  query,
  onChoose,
}: {
  id: string;
  query: { isLoading: boolean; isError: boolean; error: unknown; data?: { items: SupplyOption[] } };
  onChoose: (o: SupplyOption) => void;
}) {
  const t = useT(MSG);
  const tx = useTx();
  const items = query.data?.items ?? [];
  const empty = !query.isLoading && !query.isError && items.length === 0;
  return (
    <ul
      id={id}
      role="listbox"
      className="absolute left-0 right-0 top-[calc(100%+4px)] z-20 max-h-64 overflow-y-auto rounded-md border border-line bg-card py-1 shadow-lg"
    >
      {query.isLoading && <li className="px-3 py-2 text-type-small text-muted">{t("Searching…")}</li>}
      {query.isError && <li className="px-3 py-2 text-type-small text-danger">{tx((query.error as Error).message)}</li>}
      {empty && <li className="px-3 py-2 text-type-small text-muted">{t("No active room type or service matches.")}</li>}
      {items.map((o) => (
        <li key={`${o.kind}:${o.id}`} role="presentation">
          <ListButton
            role="option"
            onMouseDown={(e) => e.preventDefault()}
            onClick={() => onChoose(o)}
            className="justify-between"
            style={{ borderRadius: 0 }}
          >
            <span className="min-w-0 truncate text-ink">
              <span className="text-muted">{o.kind === "room_type" ? t("Room · ") : t("Service · ")}</span>
              {tx(o.label)}
            </span>
            <span className="shrink-0 text-xs text-muted">{o.supplier_name}</span>
          </ListButton>
        </li>
      ))}
    </ul>
  );
}

export function SupplyPicker({
  onPick,
  kind,
  placeholder,
  autoFocus,
}: {
  onPick: (o: SupplyOption) => void;
  kind?: SupplyOption["kind"];
  placeholder?: string;
  autoFocus?: boolean;
}) {
  const t = useT(MSG);
  const hint = placeholder ?? t("Type 2+ letters of a hotel, room or service");
  const listId = useId();
  const [text, setText] = useState("");
  const [q, setQ] = useState("");
  const [open, setOpen] = useState(false);
  const timer = useRef<number | undefined>(undefined);
  const shown = open && q.length >= 2;
  const options = useQuery({
    queryKey: ["supply", "options", "pick", kind, q],
    queryFn: () => supplyApi.options({ q, kind, limit: 20 }),
    enabled: shown,
    staleTime: 60_000,
  });

  function type(next: string) {
    setText(next);
    setOpen(true);
    window.clearTimeout(timer.current);
    timer.current = window.setTimeout(() => setQ(next.trim()), 250);
  }

  return (
    <div className="relative">
      <Input
        className={inputCls}
        value={text}
        onChange={(e) => type(e.target.value)}
        onFocus={() => setOpen(true)}
        onBlur={() => window.setTimeout(() => setOpen(false), 150)}
        placeholder={hint}
        aria-label={hint}
        autoFocus={autoFocus}
        role="combobox"
        aria-expanded={shown}
        aria-controls={listId}
        aria-autocomplete="list"
      />
      {shown && (
        <OptionList
          id={listId}
          query={options}
          onChoose={(o) => {
            onPick(o);
            setText("");
            setQ("");
            setOpen(false);
          }}
        />
      )}
    </div>
  );
}
