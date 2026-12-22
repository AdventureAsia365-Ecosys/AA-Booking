// lib/api/tourChoices.ts
// AA-1455 — typed calls for a tour's DMCs and AA hotels per night (backend routers/agency_pricing.py and
// routers/tour_hotels.py; app/b2b/dmc_choice.py, app/catalog/tour_hotels.py, app/catalog/tour_dmc_suggest.py).
// Staff only: the agency API never names a DMC or a hotel's supplier (root ADR 0024 d13).
//
//   GET    /booking/pricing/tour-dmcs/{source_id}                the tour's DMCs, chosen DMC, choice, overrides (pricing.read)
//   PUT    /booking/pricing/tour-dmcs/{source_id}                {dmc_display, supplier_id?}                    (pricing.write)
//   GET    /booking/pricing/tour-dmc-suggestions?source_id=       the tour's suggested operating DMC from CIS (AA-1438) (pricing.read)
//   POST   /booking/pricing/tour-dmc-suggestions/confirm         {items: [{source_id, supplier_id}]}            (pricing.write)
//   PUT    /booking/pricing/partner-dmc-display                  one agency's DMC override for a tour            (pricing.write)
//   DELETE /booking/pricing/partner-dmc-display/{id}                                                              (pricing.write)
//   GET    /booking/pricing/tour-hotels/{source_id}              the tour's hotel choice, AA nights, overrides   (pricing.read)
//   PUT    /booking/pricing/tour-hotels/{source_id}              {hotel_display}                                 (pricing.write)
//   PUT    /booking/pricing/tour-hotels/{source_id}/nights/{n}   {hotel_id, room_type_id, note?}: 422 with reason (pricing.write)
//   DELETE /booking/pricing/tour-hotels/{source_id}/nights/{n}                                                    (pricing.write)
//   PUT    /booking/pricing/partner-hotel-display                one agency's hotel override for a tour          (pricing.write)
//   DELETE /booking/pricing/partner-hotel-display/{id}                                                            (pricing.write)

import { bkGet, bkSend } from "./client";
import type { IsoDateTime } from "./types";

const enc = encodeURIComponent;

export type DmcDisplay = "one" | "all";
export type HotelDisplay = "dmc" | "aa" | "both";

export interface TourDmc {
  supplier_id: string;
  supplier_code: string;
  name: string;
  service_id: string;
  chosen: boolean;
}

export interface DmcOverride {
  id: string;
  partner_id: string;
  trip_plan_id: string | null;
  source_id: string | null;
  dmc_display: DmcDisplay;
  supplier_id: string | null;
  supplier_name: string | null;
  note: string | null;
  updated_by: string | null;
  updated_at: IsoDateTime;
}

export interface TourDmcs {
  source_id: string;
  trip_plan_id: string;
  dmc_display: DmcDisplay;
  /** False: the tour is priced by its components or a hand price version, so it has no DMC choice. */
  priced_by_package: boolean;
  chosen_supplier_id: string | null;
  /** AA-1471: "simulated - rehearsal" on a simulated price (pilot rehearsal, Dev only); null = a real price. */
  simulated_label?: string | null;
  dmcs: TourDmc[];
  overrides: DmcOverride[];
}

export interface DmcSuggestion {
  plan_id: string;
  source_id: string;
  supplier_id: string | null;
  suggested: { id: string; code: string; name: string } | null;
  reason: "cis_link" | "merged_from_hidden" | null;
  skip_reason: string | null;
  state: "pending" | "set" | "none";
  matches: boolean;
}

export interface DmcSuggestions {
  view_ready: boolean;
  items: DmcSuggestion[];
}

export interface DmcConfirmAnswer {
  batch_id: string | null;
  confirmed: number;
  remaining: number;
  results: { source_id: string; outcome: string; reason?: string }[];
}

export interface HotelNight {
  night_no: number;
  hotel_id: string;
  hotel_code: string;
  hotel_name: string;
  star_rating: number | null;
  room_type_id: string;
  room_type: string;
  /** The DMC hotel this AA hotel replaces today; null = the night has no separate DMC hotel part. */
  replaces: { hotel_id: string; hotel_code: string; hotel_name: string; star_rating: number | null; room_type_id: string } | null;
  prices: boolean;
  reason: string | null;
  /** Why the next tour sync drops this night (it left the itinerary); null = still in the itinerary. */
  off_itinerary: string | null;
  note: string | null;
  assigned_by: string | null;
  updated_at: IsoDateTime;
}

export interface HotelOverride {
  id: string;
  partner_id: string;
  trip_plan_id: string | null;
  source_id: string | null;
  hotel_display: HotelDisplay;
  note: string | null;
  updated_by: string | null;
  updated_at: IsoDateTime;
}

export interface TourHotels {
  source_id: string;
  trip_plan_id: string;
  hotel_display: HotelDisplay;
  priced_by_package: boolean;
  /** False: the catalog could not be read, so no night is flagged as off the itinerary. */
  itinerary_checked: boolean;
  nights: HotelNight[];
  overrides: HotelOverride[];
}

export const tourChoicesApi = {
  dmcs: (sourceId: string) => bkGet<TourDmcs>(`pricing/tour-dmcs/${enc(sourceId)}`),
  setDmcs: (sourceId: string, body: { dmc_display: DmcDisplay; supplier_id?: string | null }) =>
    bkSend<TourDmcs>(`pricing/tour-dmcs/${enc(sourceId)}`, { method: "PUT", body }),
  suggestion: (sourceId: string) => bkGet<DmcSuggestions>("pricing/tour-dmc-suggestions", { source_id: sourceId }),
  confirmSuggestion: (sourceId: string, supplierId: string) =>
    bkSend<DmcConfirmAnswer>("pricing/tour-dmc-suggestions/confirm", { body: { items: [{ source_id: sourceId, supplier_id: supplierId }] } }),
  setDmcOverride: (body: { partner_id: string; source_id: string; dmc_display: DmcDisplay; supplier_id?: string | null; note?: string | null }) =>
    bkSend<DmcOverride>("pricing/partner-dmc-display", { method: "PUT", body }),
  removeDmcOverride: (id: string) => bkSend<unknown>(`pricing/partner-dmc-display/${enc(id)}`, { method: "DELETE" }),
  hotels: (sourceId: string) => bkGet<TourHotels>(`pricing/tour-hotels/${enc(sourceId)}`),
  setHotelDisplay: (sourceId: string, hotelDisplay: HotelDisplay) =>
    bkSend<TourHotels>(`pricing/tour-hotels/${enc(sourceId)}`, { method: "PUT", body: { hotel_display: hotelDisplay } }),
  assignNight: (sourceId: string, night: number, body: { hotel_id: string; room_type_id: string; note?: string | null }) =>
    bkSend<TourHotels>(`pricing/tour-hotels/${enc(sourceId)}/nights/${night}`, { method: "PUT", body }),
  unassignNight: (sourceId: string, night: number) =>
    bkSend<TourHotels>(`pricing/tour-hotels/${enc(sourceId)}/nights/${night}`, { method: "DELETE" }),
  setHotelOverride: (body: { partner_id: string; source_id: string; hotel_display: HotelDisplay; note?: string | null }) =>
    bkSend<HotelOverride>("pricing/partner-hotel-display", { method: "PUT", body }),
  removeHotelOverride: (id: string) => bkSend<unknown>(`pricing/partner-hotel-display/${enc(id)}`, { method: "DELETE" }),
};
