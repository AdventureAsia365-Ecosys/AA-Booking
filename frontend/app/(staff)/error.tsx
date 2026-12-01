"use client";
// AA-1199 (S300 audit Q8): the kit's route error state in the kit PageFrame (Retry renders the page again; the error
// goes to the console, never on screen).
import { RouteError } from "@/ui/core/RouteStates";

export default function StaffError({ error, reset }: { error: Error & { digest?: string }; reset: () => void }) {
  return <RouteError error={error} reset={reset} frame />;
}
