"use client";
// app/supplier-answer/[token]/SupplierAnswerView.tsx — AA-1411: the DMC's answer page, light and friendly (tech lead
// S311: no sign-in, no OTP, no terms). One card, phone first (390 px): what Adventure Asia asks, then three big
// answers (Confirm / Can't do it / Confirm with a new price) and one send button. The answer the request holds is shown
// on top and can be changed while the request is open. Every state that takes no answer (already answered and booked,
// closed, ended, unknown, links off, too many tries) is a kind sentence, never an error. EN / VI switch; the page
// starts in the DMC's language when Booking knows it.

import { useState } from "react";
import {
  DECLINE_REASONS,
  answerBody,
  choicesFor,
  draftProblem,
  emptyDraft,
  takesAnswer,
  type DeclineReason,
  type LinkChoice,
  type LinkDraft,
  type LinkPage,
} from "@/lib/supplierLink";
import { Button, Field, Input, Money, Pressable, Select, Textarea } from "@/ui";
import { zonedDateTime } from "@/ui/booking/dates";
import { Callout } from "@/ui/core/Callout";
import { CurrencySelect } from "@/ui/core/CurrencySelect";
import { translator, type Lang } from "@/ui/core/i18n";
import { MSG } from "./SupplierAnswer.messages";

type T = ReturnType<typeof translator<typeof MSG.en>>;

/** A time in the request's ops time zone, with its label ("10 Mar 2027, 14:00 GMT+7"), in the page's language. */
function when(iso: string | null | undefined, timeZone: string | null | undefined, lang: Lang): string {
  const z = zonedDateTime(iso, timeZone, lang);
  return z ? `${z.text} ${z.zone}`.trim() : "";
}

function reasonText(t: T, reason: string | null): string {
  if (reason === "sold_out") return t("Sold out");
  if (reason === "other") return t("Other");
  return t("Not available");
}

type Answer = NonNullable<LinkPage["answer"]>;

function answerHead(t: T, a: Answer): string {
  if (a.outcome === "declined") return t("Can't do it ({0})", reasonText(t, a.decline_code));
  if (a.outcome === "confirmed_new_net") return t("Confirmed at {0}", `${a.new_net_amount} ${a.new_net_currency}`);
  return t("Confirmed");
}

function answerFacts(page: LinkPage, a: Answer, t: T, lang: Lang): string {
  return [
    a.supplier_ref && a.supplier_ref !== page.request?.code ? t("reference {0}", a.supplier_ref) : null,
    a.price_hold_hours ? t("price held {0} h", a.price_hold_hours) : null,
    a.via === "desk" ? t("answered by Adventure Asia staff") : null,
    when(a.answered_at, page.request?.time_zone, lang),
  ]
    .filter(Boolean)
    .join(" · ");
}

function AnswerSummary({ page, t, lang }: { page: LinkPage; t: T; lang: Lang }) {
  const a = page.answer;
  if (!a) return null;
  return (
    <Callout tone={a.outcome === "declined" ? "warning" : "success"} title={`${t("Your answer")}: ${answerHead(t, a)}`} testId="link-answer-summary">
      <span className="text-xs">{answerFacts(page, a, t, lang)}</span>
      {a.note && <span className="mt-1 block text-xs">“{a.note}”</span>}
    </Callout>
  );
}

function Asked({ page, t, lang }: { page: LinkPage; t: T; lang: Lang }) {
  const r = page.request;
  if (!r?.items) return null;
  return (
    <section className="flex flex-col gap-3" data-testid="link-asked">
      <p className="text-type-body text-ink">{t("Hello {0},", r.supplier_name)}</p>
      <p className="text-type-body text-body">{t("Adventure Asia asks whether you can serve the request below.")}</p>
      {r.due_at && <p className="text-type-body font-semibold text-ink">{t("Please answer by {0}.", when(r.due_at, r.time_zone, lang))}</p>}
      <ol className="flex flex-col gap-2">
        {r.items.map((item, n) => (
          <li key={n} className="rounded-lg border border-line bg-card px-3 py-2 text-type-body text-body [overflow-wrap:anywhere]">
            <span className="block">{item.description}</span>
            {item.net_amount && (
              <span className="mt-1 block text-xs text-muted">
                {t("Net expected")} <Money amount={item.net_amount} currency={item.net_currency} />
              </span>
            )}
          </li>
        ))}
      </ol>
      {r.net_total && r.items.length > 1 && (
        <p className="text-type-body text-ink">
          {t("Total net expected")} <Money amount={r.net_total} currency={r.net_currency} strong />
        </p>
      )}
    </section>
  );
}

const CHOICE_TEXT: Record<LinkChoice, { title: Parameters<T>[0]; text: Parameters<T>[0] }> = {
  confirm: { title: "Confirm", text: "Yes, as asked." },
  decline: { title: "Can't do it", text: "We cannot serve it this time." },
  new_price: { title: "Confirm with a new price", text: "Yes, at another total." },
};

function Choices({ page, d, set, t }: { page: LinkPage; d: LinkDraft; set: (p: Partial<LinkDraft>) => void; t: T }) {
  return (
    <div className="grid grid-cols-1 gap-2" role="radiogroup" aria-label={t("Your answer")}>
      {choicesFor(page).map((c) => (
        <Pressable
          key={c}
          role="radio"
          aria-checked={d.choice === c}
          testId={`link-choice-${c}`}
          onClick={() => set({ choice: c })}
        >
          <span className={`block min-h-[56px] rounded-xl border px-4 py-3 text-left ${d.choice === c ? "border-accent bg-accent-tint" : "border-line bg-card"}`}>
            <span className="block text-type-body font-semibold text-ink">{t(CHOICE_TEXT[c].title)}</span>
            <span className="block text-xs text-muted">{t(CHOICE_TEXT[c].text)}</span>
          </span>
        </Pressable>
      ))}
    </div>
  );
}

function Fields({ page, d, set, t }: { page: LinkPage; d: LinkDraft; set: (p: Partial<LinkDraft>) => void; t: T }) {
  if (!d.choice) return null;
  const reasons: Record<DeclineReason, string> = { supplier_unavailable: t("Not available"), sold_out: t("Sold out"), other: t("Other") };
  return (
    <div className="flex flex-col gap-3">
      {d.choice === "new_price" && (
        <div className="grid grid-cols-[minmax(0,1fr)_auto] items-end gap-2">
          <Field label={t("Your total net for everything above")} required className="min-w-0">
            <Input value={d.amount} inputMode="decimal" autoComplete="off" onChange={(e) => set({ amount: e.target.value })} data-testid="link-amount" />
          </Field>
          <Field label={t("Currency")}>
            <CurrencySelect value={d.currency} enabled={page.currencies} onChange={(e) => set({ currency: e.target.value })} />
          </Field>
        </div>
      )}
      {d.choice === "new_price" && page.needs_price_hold && (
        <Field label={t("How many hours do you hold this price?")} required hint={t("For example 48. We pass the price on to our client within that time.")}>
          <Input value={d.holdHours} inputMode="numeric" onChange={(e) => set({ holdHours: e.target.value })} data-testid="link-hold-hours" />
        </Field>
      )}
      {d.choice === "decline" ? (
        <Field label={t("Reason")}>
          <Select value={d.reason} onChange={(e) => set({ reason: e.target.value as DeclineReason })}>
            {DECLINE_REASONS.map((r) => (
              <option key={r} value={r}>
                {reasons[r]}
              </option>
            ))}
          </Select>
        </Field>
      ) : (
        <Field label={t("Your booking reference (optional)")}>
          <Input value={d.reference} maxLength={100} onChange={(e) => set({ reference: e.target.value })} />
        </Field>
      )}
      <Field label={t("Note (optional)")}>
        <Textarea value={d.note} rows={2} maxLength={500} onChange={(e) => set({ note: e.target.value })} />
      </Field>
    </div>
  );
}

const PROBLEM_TEXT = {
  choose: "Please choose an answer.",
  amount: "Please type the total as a number, for example 1250 or 1250.50.",
  zero: "The new price must be above 0. If you cannot take it, tell us you can't do it.",
  currency: "Please choose a currency.",
  hold: "Please give the hours, from 1 to 720.",
  note: "The note is a little long (500 characters at most).",
  reference: "The reference is a little long (100 characters at most).",
} as const;

/** The kind page of a state that takes no answer. */
function Resting({ page, t, lang }: { page: LinkPage; t: T; lang: Lang }) {
  const texts: Record<string, [Parameters<T>[0], Parameters<T>[0]]> = {
    locked: ["This request is already answered or closed", "Thank you, nothing more is needed. If something changed, please reply to our e-mail."],
    closed: ["This request is already answered or closed", "Thank you, nothing more is needed. If something changed, please reply to our e-mail."],
    expired: ["This link has ended", "Please use the link in our latest e-mail, or simply reply to it."],
    unknown: ["We could not find this request", "Please use the link in our latest e-mail, or simply reply to it."],
    off: ["Please answer by e-mail", "Simply reply to our e-mail with your answer. Thank you!"],
    busy: ["One moment, please", "Please try again in a minute."],
  };
  const [title, text] = texts[page.state] ?? texts.unknown;
  return (
    <section className="flex flex-col gap-3" data-testid={`link-state-${page.state}`}>
      <h2 className="text-type-h3 font-semibold text-ink">{t(title)}</h2>
      <p className="text-type-body text-body">{t(text)}</p>
      <AnswerSummary page={page} t={t} lang={lang} />
    </section>
  );
}

async function send(token: string, body: Record<string, unknown>): Promise<LinkPage | null> {
  try {
    const res = await fetch("/api/supplier-answer", {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify({ ...body, token }),
    });
    return res.ok ? ((await res.json()) as LinkPage) : null;
  } catch {
    return null;
  }
}

function Banners({ page, t }: { page: LinkPage; t: T }) {
  if (page.result === "saved") {
    return (
      <Callout tone="success" title={t("Thank you! Your answer is saved.")} testId="link-saved">
        {t("You can change it here while the request is open.")}
      </Callout>
    );
  }
  if (page.result === "stale") return <Callout tone="info">{t("Your answer was already saved (shown above). You can change it below.")}</Callout>;
  if (page.result === "new_net_passed_on") {
    return (
      <Callout tone="warning">
        {t("Your new price is already with our client. To change it, give the price again or tell us you can't do it.")}
      </Callout>
    );
  }
  return null;
}

function AnswerForm({ token, page, t, onPage }: { token: string; page: LinkPage; t: T; onPage: (p: LinkPage) => void }) {
  const [draft, setDraft] = useState<LinkDraft>(() => emptyDraft(page));
  const [sending, setSending] = useState(false);
  const [failed, setFailed] = useState(false);
  const set = (p: Partial<LinkDraft>) => setDraft((d) => ({ ...d, ...p }));
  const problem = draftProblem(draft, page);
  const submit = async () => {
    if (problem || sending) return;
    setSending(true);
    setFailed(false);
    const next = await send(token, answerBody(draft, page));
    setSending(false);
    if (next) onPage(next);
    else setFailed(true);
  };
  return (
    <section className="flex flex-col gap-3" aria-label={t("Your answer")}>
      <h2 className="text-type-h3 font-semibold text-ink">{t("Your answer")}</h2>
      <Choices page={page} d={draft} set={set} t={t} />
      <Fields page={page} d={draft} set={set} t={t} />
      {problem && problem !== "choose" && <p className="text-xs text-danger">{t(PROBLEM_TEXT[problem])}</p>}
      {failed && <p className="text-xs text-danger">{t("Could not send your answer. Please try again.")}</p>}
      <Button variant="primary" size="lg" disabled={!!problem || sending} onClick={submit} testId="link-send">
        {sending ? t("Sending…") : t("Send my answer")}
      </Button>
    </section>
  );
}

function Header({ page, t, lang, setLang }: { page: LinkPage; t: T; lang: Lang; setLang: (l: Lang) => void }) {
  return (
    <header className="mb-4 flex items-start justify-between gap-3">
      <div className="min-w-0">
        <p className="text-xs font-semibold uppercase tracking-wide text-muted">Adventure Asia</p>
        {page.request && (
          <h1 className="text-type-h3 font-semibold text-ink">
            {t("Booking request")} <span className="whitespace-nowrap">{page.request.code}</span>
          </h1>
        )}
      </div>
      <div role="group" aria-label={t("Language")} className="flex shrink-0 gap-1">
        {(["en", "vi"] as const).map((l) => (
          <Button key={l} size="sm" variant={lang === l ? "primary" : "ghost"} onClick={() => setLang(l)} testId={`link-lang-${l}`}>
            {l.toUpperCase()}
          </Button>
        ))}
      </div>
    </header>
  );
}

export function SupplierAnswerView({ token, initial }: { token: string; initial: LinkPage }) {
  const [page, setPage] = useState<LinkPage>(initial);
  const [lang, setLang] = useState<Lang>(initial.language);
  const [shown, setShown] = useState(false);
  // A new form (an empty draft) after every saved answer: the key changes with the answer's version.
  const [formKey, setFormKey] = useState(0);
  const t = translator(MSG, lang);
  const open = takesAnswer(page.state);
  const formShown = open && (!page.answer || shown);
  const onPage = (next: LinkPage) => {
    setPage(next);
    if (next.result === "saved") {
      setShown(false);
      setFormKey((k) => k + 1);
    }
  };
  return (
    <div className="w-full max-w-[560px] rounded-2xl border border-line bg-card px-4 py-5 shadow-sm sm:px-6" data-testid="supplier-answer-page">
      <Header page={page} t={t} lang={lang} setLang={setLang} />
      {!open && <Resting page={page} t={t} lang={lang} />}
      {open && (
        <div className="flex flex-col gap-4">
          <Banners page={page} t={t} />
          <AnswerSummary page={page} t={t} lang={lang} />
          <Asked page={page} t={t} lang={lang} />
          {!formShown && (
            <Button variant="secondary" onClick={() => setShown(true)} testId="link-change">
              {t("Change my answer")}
            </Button>
          )}
          {formShown && <AnswerForm key={formKey} token={token} page={page} t={t} onPage={onPage} />}
        </div>
      )}
      <p className="mt-5 text-center text-xs text-muted">{t("No sign-in needed. Adventure Asia, automatic page.")}</p>
    </div>
  );
}
