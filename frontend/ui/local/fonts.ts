// ui/local/fonts.ts
// AA-1199 (S300 audit Q15): Booking's own script face, Satisfy (the login splash line only, >= 32 px, design system
// §2.2), self-hosted with next/font like the kit's brand faces (ui/core/fonts.ts). It sets --font-satisfy, which
// --bk-font-script in ui/booking-tokens.css reads.
import { Satisfy } from "next/font/google";

const satisfy = Satisfy({ subsets: ["latin"], weight: "400", display: "swap", variable: "--font-satisfy" });

/** The class name that defines --font-satisfy; put it on <html> next to the kit's KIT_FONT_CLASS. */
export const BOOKING_FONT_CLASS = satisfy.variable;
