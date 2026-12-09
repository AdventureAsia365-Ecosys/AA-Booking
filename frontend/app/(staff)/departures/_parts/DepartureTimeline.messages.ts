// app/(staff)/departures/_parts/DepartureTimeline.messages.ts
// AA-1323: the English and Vietnamese text of DepartureTimeline.tsx (kit core/i18n.ts). The keys are the English text.
import { defineMessages } from "@/ui/core/i18n";
import { phrasebook } from "@/ui/local/phrasebook";

export const MSG = phrasebook(
  defineMessages(
    {
      ", open incident": ", open incident",
      "Departures by trip plan and day": "Departures by trip plan and day",
      "Loading the departures of this month…": "Loading the departures of this month…",
      "Loading…": "Loading…",
      "No departure this month with these filters.": "No departure this month with these filters.",
      "No departure this month.": "No departure this month.",
      "Tour {0}": (...a: unknown[]) => `Tour ${a[0]}`,
      "Trip plan": "Trip plan",
      "at risk": "at risk",
      cancelled: "cancelled",
      guaranteed: "guaranteed",
      scheduled: "scheduled",
      "1 departure": "1 departure",
      "{0} departures": (...a: unknown[]) => `${a[0]} departures`,
      "{0}, {1}: {2} sold, {3} held, {4} free of {5}, {6}{7}": (...a: unknown[]) =>
        `${a[0]}, ${a[1]}: ${a[2]} sold, ${a[3]} held, ${a[4]} free of ${a[5]}, ${a[6]}${a[7]}`,
    },
    {
      ", open incident": ", có sự cố đang mở",
      "Departures by trip plan and day": "Chuyến khởi hành theo kế hoạch chuyến đi và ngày",
      "Loading the departures of this month…": "Đang tải chuyến khởi hành của tháng…",
      "Loading…": "Đang tải…",
      "No departure this month with these filters.": "Tháng này không có chuyến khởi hành nào khớp bộ lọc.",
      "No departure this month.": "Tháng này không có chuyến khởi hành.",
      "Tour {0}": (...a: unknown[]) => `Tour ${a[0]}`,
      "Trip plan": "Kế hoạch chuyến đi",
      "at risk": "có rủi ro",
      cancelled: "đã huỷ",
      guaranteed: "chắc chắn khởi hành",
      scheduled: "theo lịch",
      "1 departure": "1 chuyến khởi hành",
      "{0} departures": (...a: unknown[]) => `${a[0]} chuyến khởi hành`,
      "{0}, {1}: {2} sold, {3} held, {4} free of {5}, {6}{7}": (...a: unknown[]) =>
        `${a[0]}, ${a[1]}: đã bán ${a[2]}, giữ chỗ ${a[3]}, còn trống ${a[4]} trên ${a[5]}, ${a[6]}${a[7]}`,
    },
  ),
);
