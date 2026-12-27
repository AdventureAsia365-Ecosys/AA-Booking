"use client";
// app/(staff)/cases/[code]/proposals/[n]/appliedPrice.ts
// AA-1484 — the price settings of the proposal builder count as not saved until "Apply price" stores them on the version:
// an override typed and not applied is lost when the page is left, so the page asks. A person who cannot edit has every
// setting disabled, so nothing changes there.

import { useState } from "react";
import type { PriceInput } from "@/lib/api/proposals";
import type { PriceSettingsValue } from "@/ui/booking/PricePanel";

/** The body of POST …/price: the override and its reason only when typed. */
export function priceInput(p: PriceSettingsValue): PriceInput {
  return {
    channel: p.channel,
    currency: p.currency,
    peak: p.peak,
    ...(p.override.trim() ? { override_total: p.override.trim() } : {}),
    ...(p.overrideReason.trim() ? { override_reason: p.overrideReason.trim() } : {}),
  };
}

/** The settings to compare: a reason counts only with an override (its field is hidden without one). */
function signature(p: PriceSettingsValue): string {
  const override = p.override.trim();
  return JSON.stringify([p.channel, p.currency, p.peak, override, override ? p.overrideReason.trim() : ""]);
}

export function useAppliedPrice(price: PriceSettingsValue, itemsDirty: boolean) {
  const now = signature(price);
  const [opening] = useState(now);
  const [applied, setApplied] = useState(now);
  return {
    /** The page holds something to lose: items not saved, or settings that differ from the ones applied last (or shown
     *  at opening). */
    unsaved: itemsDirty || now !== applied,
    afterApply: (sent: PriceSettingsValue) => setApplied(signature(sent)),
    /** A save of the items clears the price: an override applied before is then only in the form again. */
    afterSave: (total: string | null) => {
      if (total == null) setApplied(opening);
    },
  };
}
