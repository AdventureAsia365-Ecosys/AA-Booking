// lib/api/currencies.ts
// AA-1219 — GET /booking/currencies: what a staff currency picker may offer. `enabled` = the CIS Enabled currencies
// (AA-1191, USD first, USD only today); `selling` = the pricing engine's selling currencies; `quote` = the B2B quote and
// tariff currencies. Pickers offer `enabled` narrowed to their field's list (kit CurrencySelect): no page keeps a
// currency list of its own (kit check-currency-literals.mjs).

import { bkGet } from "./client";

export interface BookingCurrencies {
  enabled: string[];
  base: string;
  selling: string[];
  quote: string[];
}

export const currenciesApi = {
  get: () => bkGet<BookingCurrencies>("currencies"),
};
