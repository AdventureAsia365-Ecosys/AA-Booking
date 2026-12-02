"use client";
// ui/booking/currencies.tsx
// AA-1219 — the staff app's currency source. `BookingCurrencies` (mounted once in the staff layout) reads
// GET /booking/currencies and hands the enabled list to the kit provider, so every kit `CurrencySelect` offers only the
// enabled currencies (USD only while loading or when the read fails). `useCurrencyLists()` gives a field its own
// narrower list (`selling` for prices and trip cases, `quote` for B2B quotes and the tariff); null while unknown, and
// the picker then offers the enabled currencies (the API still checks).

import type { ReactNode } from "react";
import { useQuery } from "@tanstack/react-query";
import { currenciesApi } from "@/lib/api/currencies";
import { EnabledCurrenciesProvider } from "../core/useEnabledCurrencies";

const KEY = ["booking", "currencies"] as const;

function useCurrencies() {
  return useQuery({ queryKey: KEY, queryFn: currenciesApi.get, staleTime: 5 * 60_000, retry: false });
}

export function BookingCurrencies({ children }: { children?: ReactNode }) {
  const q = useCurrencies();
  return <EnabledCurrenciesProvider currencies={q.data?.enabled}>{children}</EnabledCurrenciesProvider>;
}

export function useCurrencyLists(): { selling: string[] | null; quote: string[] | null } {
  const q = useCurrencies();
  return { selling: q.data?.selling ?? null, quote: q.data?.quote ?? null };
}
