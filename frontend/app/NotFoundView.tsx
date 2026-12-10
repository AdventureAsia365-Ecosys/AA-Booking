"use client";
// app/NotFoundView.tsx — the client part of app/not-found.tsx (AA-1239, S300 UI audit P2-06): the kit PageNotFound
// (one h1, one sentence, the start page) in the standalone frame, inside the kit language provider. The 404 renders
// outside the staff shell (an unknown address matches no staff route), so it sets up the provider itself; the
// language store holds functions, so the server file passes only the language it read from the cookie.

import { I18nProvider, PageNotFound, langStore, type Lang } from "@/ui";
import { StandaloneFrame } from "@/ui/local/StandaloneFrame";

export function NotFoundView({ initialLang }: { initialLang?: Lang }) {
  return (
    <I18nProvider store={langStore} initialLang={initialLang}>
      <StandaloneFrame className="bg-bg px-4">
        <PageNotFound homeHref="/today" />
      </StandaloneFrame>
    </I18nProvider>
  );
}
