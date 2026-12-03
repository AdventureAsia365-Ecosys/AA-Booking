// ui/booking/zonedTime.ts — S303 live check (AA-1357): an instant shown in a named time zone with the zone's label,
// "5 Dec 2026, 14:00 GMT+7", like the CRM's due times. The B2B desk's Supplier requests show their due time in the ops
// time zone the API sends (`time_zone`, setting b2b_ops_timezone), so every staff member reads the same clock whatever
// the browser's zone. Pure helpers, tested by zonedTime.test.mjs.

const LOCALE = { en: "en-GB", vi: "vi-VN" } as const;

export interface ZonedTime {
  /** "5 Dec 2026, 14:00" in the zone */
  text: string;
  /** the zone's offset label, "GMT+7" */
  zone: string;
  /** the instant (ISO, UTC) for <time dateTime> */
  iso: string;
}

function zoneLabel(d: Date, timeZone: string | undefined): string {
  const parts = new Intl.DateTimeFormat("en-US", { timeZone, timeZoneName: "shortOffset" }).formatToParts(d);
  return parts.find((p) => p.type === "timeZoneName")?.value ?? "";
}

function format(d: Date, timeZone: string | undefined, lang: "en" | "vi"): ZonedTime {
  const text = d.toLocaleString(LOCALE[lang] ?? "en-GB", {
    timeZone,
    day: "numeric",
    month: "short",
    year: "numeric",
    hour: "2-digit",
    minute: "2-digit",
    hour12: false,
  });
  return { text, zone: zoneLabel(d, timeZone), iso: d.toISOString() };
}

/** `value` in `timeZone` (an IANA name) with its label; an unknown or missing zone falls back to the browser's own
 *  zone (still labelled). Null for no value or a value that is not a date. */
export function zonedDateTime(
  value: string | Date | null | undefined,
  timeZone: string | null | undefined,
  lang: "en" | "vi" = "en",
): ZonedTime | null {
  if (value == null || value === "") return null;
  const d = value instanceof Date ? value : new Date(value);
  if (Number.isNaN(d.getTime())) return null;
  try {
    return format(d, timeZone || undefined, lang);
  } catch {
    return format(d, undefined, lang);
  }
}
