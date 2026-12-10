// app/not-found.tsx — AA-683: unknown URL (outside the spec §3 route map). AA-1239 (S300 UI audit P2-06): the kit
// PageNotFound, the one 404 of every app (an h1 that says what happened, one sentence, the start page: Today). The
// browser tab reads "Page not found · Booking" (root layout title template). The page language follows the staff
// choice (cookie bk_lang), like the shell.
import type { Metadata } from "next";
import { cookies } from "next/headers";
import { langFromCookie } from "@/ui/core/i18n";
import { langStore } from "@/ui/local/lang";
import { NotFoundView } from "./NotFoundView";

export const metadata: Metadata = { title: "Page not found" };

export default async function NotFound() {
  const lang = langFromCookie((await cookies()).get(langStore.cookieName)?.value);
  return <NotFoundView initialLang={lang} />;
}
