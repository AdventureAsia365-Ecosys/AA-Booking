// lib/api/packagePrice.ts
// AA-1381 — the one-tour DMC package price form and Quick add DMC (backend routers/package_price.py).
//
//   GET  /booking/suppliers/{ref}/package-price?tour_key=     the form of one tour of one DMC     (supply.read)
//   POST /booking/suppliers/{ref}/package-price[?dry_run=true] the tour's price into the DMC's open package draft
//                                                              (supply.write; 422 package_price_invalid + errors)
//   GET  /booking/suppliers/quick-add/options                  the currencies and payment bases offered (supply.read)
//   POST /booking/suppliers/quick-add                          a new DMC (pending) with its open package draft
//                                                              (supply.write)

import { bkGet, bkSend } from "./client";
import type { RateSheetPackage } from "./suppliers";
import type { IsoDate } from "./types";

const enc = encodeURIComponent;

/** One group size of the pricing policy in force: the form cell `field` ("net:5-7") and its grid header. */
export interface PackageBand {
  pax_min: number;
  pax_max: number | null;
  field: string;
  column: string;
}

export interface PackageContract {
  id: string;
  title: string;
  valid_from: IsoDate;
  valid_to: IsoDate | null;
  currency: string;
  status: string;
}

export interface PackageNet {
  pax_min: number;
  pax_max: number | null;
  net: string | null;
}

/** The tour's values as the form shows them (`periods` = date ranges in the source; the form edits the first). */
export interface PackageValues {
  nets: PackageNet[];
  single_supplement: string | null;
  child_net: string | null;
  child_age_min: number | null;
  child_age_max: number | null;
  valid_from: IsoDate | null;
  valid_to: IsoDate | null;
  notes: string | null;
  periods: number;
}

export interface PackagePriceForm {
  supplier: { id: string; code: string; company_name: string; status: string };
  tour: { tour_key: string; title: string | null; package_status: string | null };
  bands: PackageBand[];
  currencies: string[];
  default_currency: string;
  /** The DMC's open package draft the save writes into (null: the save creates one, `new_draft`). */
  draft: PackageContract | null;
  new_draft: { title: string; valid_from: IsoDate };
  source: "draft" | "published" | null;
  source_contract: PackageContract | null;
  values: PackageValues | null;
}

export interface PackagePriceBody {
  tour_key: string;
  currency?: string | null;
  valid_from?: IsoDate | null;
  valid_to?: IsoDate | null;
  nets: PackageNet[];
  single_supplement?: string | null;
  child_net?: string | null;
  child_age_min?: string | null;
  child_age_max?: string | null;
  notes?: string | null;
}

/** One problem of a save (the grid's sheet / row / column) with the form cell it belongs to (null: the whole form). */
export interface PackagePriceProblem {
  sheet: string;
  row: number | null;
  column: string | null;
  code: string;
  message: string;
  field: string | null;
}

export interface PackagePriceSaved {
  dry_run: boolean;
  supplier: { id: string; code: string; status: string };
  contract: PackageContract & { created: boolean };
  package: RateSheetPackage | null;
  rates: number;
  replaced: number;
}

export interface QuickAddBody {
  company_name: string;
  country_code: string;
  contact_email: string;
  currency: string;
  payment_terms: { basis: string; deposit_percent?: number | null; due_days?: number | null };
}

export interface QuickAddResult {
  supplier: { id: string; code: string; company_name: string; status: string; country_code: string; categories: string[] };
  contract: { id: string; title: string; status: string; valid_from: IsoDate; currency: string };
}

/** The supplier cost currencies and the active payment bases the contract terms map (in that order). */
export interface QuickAddOptions {
  currencies: string[];
  bases: string[];
}

/** The basis whose deposit percentage the terms take (backend profile.DEPOSIT_BASIS). */
export const DEPOSIT_BASIS = "deposit_balance";

export const packagePriceApi = {
  form: (ref: string, tourKey: string) => bkGet<PackagePriceForm>(`suppliers/${enc(ref)}/package-price`, { tour_key: tourKey }),
  save: (ref: string, body: PackagePriceBody, dryRun = false) =>
    bkSend<PackagePriceSaved>(`suppliers/${enc(ref)}/package-price${dryRun ? "?dry_run=true" : ""}`, { body }),
  quickAddOptions: () => bkGet<QuickAddOptions>("suppliers/quick-add/options"),
  quickAdd: (body: QuickAddBody) => bkSend<QuickAddResult>("suppliers/quick-add", { body }),
};
