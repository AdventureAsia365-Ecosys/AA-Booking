"use client";
// app/(staff)/b2b-desk/_parts/AlternativesDrawer.tsx — AA-1365 scope 4: after a supplier declines, the same-class
// alternatives of each item it was asked for (a hotel room: other hotels of the same class in the same destination; a
// service: the same type in the same destination; never the supplier that declined). Staff pick the ones to offer; the
// offer is recorded and gives the text to send the agency, which chooses by quoting one again in its CRM (that quote
// asks the new supplier first). Nets show only with pricing.read; the text never carries a price or a contact. The
// text is a draft staff edit before they send it themselves (AA sends nothing to the agency from here).

import { useState } from "react";
import { useMutation, useQuery } from "@tanstack/react-query";
import { ApiError } from "@/lib/api/client";
import { bookingChangesApi, type AlternativeItem } from "@/lib/api/bookingChanges";
import { Button, Checkbox, Drawer, Money, Pill, Textarea, useToast } from "@/ui";
import { useT } from "@/ui/core/useI18n";
import { MSG } from "./AlternativesDrawer.messages";

function errorText(e: unknown): string {
  return e instanceof ApiError || e instanceof Error ? e.message : "Something went wrong";
}

function ItemBlock({ item, chosen, toggle }: { item: AlternativeItem; chosen: Set<string>; toggle: (id: string) => void }) {
  const t = useT(MSG);
  return (
    <section className="flex flex-col gap-2 rounded-lg border border-line2 p-3 text-type-small">
      <p className="font-medium text-ink">{item.description}</p>
      <p className="text-muted">
        {item.service_date}
        {item.nights ? t(" · {0} night(s)", item.nights) : ""} · {t("{0} traveller(s)", item.pax)}
        {item.declined_net_per_unit && (
          <> · {t("declined at")} <Money amount={item.declined_net_per_unit.amount} currency={item.declined_net_per_unit.currency} /></>
        )}
      </p>
      {item.kind === "tour" && <p className="text-muted">{t("A whole tour: choose its operator on the trip plan.")}</p>}
      {item.kind !== "tour" && item.candidates.length === 0 && (
        <p className="text-muted">{t("No other supplier of the same class here yet.")}</p>
      )}
      {item.candidates.map((c) => (
        <div key={c.component_id} className="flex flex-wrap items-center gap-2">
          <Checkbox label={c.title} checked={chosen.has(c.component_id)} onChange={() => toggle(c.component_id)} />
          <span className="text-xs text-muted">{c.supplier}</span>
          {c.star_rating !== null && <span className="text-xs text-muted">{t("{0} stars", c.star_rating)}</span>}
          {c.has_rate ? (
            c.net && (
              <span className="text-xs text-muted">
                <Money amount={c.net.amount} currency={c.net.currency} /> / {c.unit}
              </span>
            )
          ) : (
            <Pill tone="warning">{t("No rate on that date")}</Pill>
          )}
        </div>
      ))}
    </section>
  );
}

export function AlternativesDrawer({ code, onClose }: { code: string | null; onClose: () => void }) {
  const t = useT(MSG);
  const toast = useToast();
  const [chosen, setChosen] = useState<Set<string>>(new Set());
  const [text, setText] = useState<string | null>(null);
  const q = useQuery({
    queryKey: ["b2b-desk", "alternatives", code],
    queryFn: () => bookingChangesApi.alternatives(code ?? ""),
    enabled: code !== null,
    retry: false,
  });
  const offer = useMutation({
    mutationFn: () => bookingChangesApi.offer(code ?? "", [...chosen]),
    onSuccess: (r) => {
      setText(r.text);
      toast.success(t("Offer recorded: send the text to the agency"));
    },
    onError: (e) => toast.error(errorText(e)),
  });
  const toggle = (id: string) => {
    const next = new Set(chosen);
    if (next.has(id)) next.delete(id);
    else next.add(id);
    setChosen(next);
    setText(null);
  };
  const close = () => {
    setChosen(new Set());
    setText(null);
    onClose();
  };
  return (
    <Drawer
      open={code !== null}
      onClose={close}
      title={t("Alternatives for {0}", code ?? "")}
      width={560}
      testId="alternatives-drawer"
      footer={
        <Button variant="primary" disabled={chosen.size === 0 || offer.isPending} onClick={() => offer.mutate()}>
          {t("Offer to the agency ({0})", chosen.size)}
        </Button>
      }
    >
      <div className="flex flex-col gap-3">
        {q.isError && <p className="text-type-small text-danger">{errorText(q.error)}</p>}
        {q.data && (
          <p className="text-type-small text-muted">
            {t("{0} declined. Same class, other suppliers; the agency picks one by quoting it again.", q.data.supplier)}
          </p>
        )}
        {q.data?.items.map((item) => <ItemBlock key={item.item_no} item={item} chosen={chosen} toggle={toggle} />)}
        {text !== null && (
          <>
            <Textarea value={text} onChange={(e) => setText(e.target.value)} rows={8} aria-label={t("Text for the agency")} />
            <p className="text-xs text-muted">{t("A draft: edit it before you send it to the agency.")}</p>
          </>
        )}
      </div>
    </Drawer>
  );
}
