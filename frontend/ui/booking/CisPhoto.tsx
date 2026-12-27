"use client";
// ui/booking/CisPhoto.tsx
// AA-679 — a CIS catalog photo. AA-1480: `url` is the finished address of one size as CIS publishes it (API fields
// `url_small` / `url_large` of a photo, `cover_url_small` / `cover_url_large` of a cover) and is used as sent: which host
// serves the photos is a CIS setting, so nothing here joins a host and a path. The caller picks the size by the field it
// passes. `path` is only the photo's identity. A plain lazy <img>: the image is already sized by CIS, so next/image
// optimisation (and a remotePatterns entry) would only add a hop.
// AA-996 (Figma audit items 2 and 3): no photo, or a photo that fails to load, renders the same neutral tile of the
// same box (a soft panel with an optional short label such as an ISO code), never the browser's broken-image glyph or
// an "image off" icon.
// `fit` sets object-fit on the image ("contain" for a lightbox that must show the whole photo); it is a prop rather
// than a caller class because Tailwind emits `.object-cover` after `.object-contain`, so a caller's `object-contain`
// next to a hard-coded `object-cover` would lose. `onLoadError` lets a caller react when the photo it asked for is not
// shown (e.g. switch a caption that describes it).

import { useState } from "react";
import { useTx } from "@/ui/local/useTx";

export function CisPhoto({
  url,
  path,
  alt,
  className = "",
  fallbackLabel,
  fit = "cover",
  onLoadError,
}: {
  /** The finished URL of the size to show; no URL = the neutral tile. */
  url: string | null | undefined;
  /** The photo's identity (CIS path), remembered when it fails to load; a hand-made cover has none. */
  path: string | null | undefined;
  alt: string;
  className?: string;
  /** Short text on the neutral tile when there is no photo (an ISO code, "No photo"); empty tile when omitted. */
  fallbackLabel?: string;
  /** object-fit of the image: "cover" (default) crops to the box, "contain" shows the whole photo. */
  fit?: "cover" | "contain";
  /** Called once when the image fails to load and the neutral tile replaces it. */
  onLoadError?: () => void;
}) {
  const tx = useTx();
  // The photo that failed to load, so another photo (a re-render with a new path) is tried again without an effect.
  const [failed, setFailed] = useState<string | null>(null);
  const id = path || url;
  if (!url || failed === id) {
    return (
      <span
        role={fallbackLabel ? "img" : undefined}
        aria-label={fallbackLabel ? alt || fallbackLabel : undefined}
        aria-hidden={fallbackLabel ? undefined : true}
        data-cis-photo="none"
        className={`grid place-items-center overflow-hidden bg-panel bg-gradient-to-br from-panel to-line/60 text-muted2 ${className}`}
      >
        {fallbackLabel && <span className="select-none px-1 text-center text-type-caption font-semibold uppercase tracking-[0.08em]">{tx(fallbackLabel)}</span>}
      </span>
    );
  }
  return (
    // eslint-disable-next-line @next/next/no-img-element -- CIS-served, already sized (see header)
    <img
      src={url}
      alt={alt}
      loading="lazy"
      decoding="async"
      onError={() => {
        setFailed(id ?? null);
        onLoadError?.();
      }}
      className={`bg-panel ${fit === "contain" ? "object-contain" : "object-cover"} ${className}`}
    />
  );
}
