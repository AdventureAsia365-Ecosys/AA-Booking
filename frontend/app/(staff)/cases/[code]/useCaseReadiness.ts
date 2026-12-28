"use client";
// app/(staff)/cases/[code]/useCaseReadiness.ts — AA-1319: the supplier bookings of a case and what still blocks the trip
// (AA-1363), read once for the "Ready to travel" card and the header's next step (shared React Query keys). The readiness
// is read again after every change of the bookings: their read time is part of its key.

import { useQuery } from "@tanstack/react-query";
import { supplierBookingsApi } from "@/lib/api/supplierBookings";

export function useCaseReadiness(code: string, enabled: boolean) {
  const bookings = useQuery({ queryKey: ["supplier-bookings", code], queryFn: () => supplierBookingsApi.forCase(code), enabled });
  const readiness = useQuery({
    queryKey: ["trip-readiness", code, bookings.dataUpdatedAt],
    queryFn: () => supplierBookingsApi.readiness(code),
    enabled: enabled && !bookings.isPending,
  });
  return { bookings, readiness };
}
