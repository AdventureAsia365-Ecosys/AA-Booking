// app/(staff)/b2b-desk/_parts/useNow.ts — B2B desk UX: the wall clock for due chips and "overdue", read in an effect and
// refreshed every minute (render stays pure: no Date.now() during render, react-hooks/purity).
import { useEffect, useState } from "react";

const TICK_MS = 60_000; // technical-constant: a due chip reads in minutes or hours, so a minute is precise enough

export function useNow(): number {
  const [now, setNow] = useState(0);
  useEffect(() => {
    const tick = () => setNow(Date.now());
    tick();
    const id = setInterval(tick, TICK_MS);
    return () => clearInterval(id);
  }, []);
  return now;
}
