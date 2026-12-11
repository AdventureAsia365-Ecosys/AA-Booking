// app/api/supplier-answer/route.ts — AA-1411: the DMC's answer from the public page /supplier-answer/<token>.
// No staff session (the token in the body is the only key); same-origin writes only; the body is small JSON (at most
// 4 KB) and passed to POST /booking/supplier-link/v1/answer with the token in the X-Supplier-Link header
// (lib/supplierLinkServer.ts). The API rate-limits per link and checks everything again.

import { NextRequest, NextResponse } from "next/server";
import { isSameOrigin } from "@/lib/sameOrigin";
import { sendLinkAnswer } from "@/lib/supplierLinkServer";

export const dynamic = "force-dynamic";

const MAX_BODY_BYTES = 4_096;

export async function POST(req: NextRequest) {
  if (!isSameOrigin(req, { strict: true })) {
    return NextResponse.json({ detail: "bad_origin", message: "Cross-site request refused." }, { status: 403 });
  }
  const text = await req.text();
  if (text.length > MAX_BODY_BYTES) {
    return NextResponse.json({ detail: "too_large", message: "The answer is too long." }, { status: 413 });
  }
  let parsed: unknown;
  try {
    parsed = JSON.parse(text);
  } catch {
    return NextResponse.json({ detail: "bad_json", message: "Invalid answer." }, { status: 400 });
  }
  if (!parsed || typeof parsed !== "object" || Array.isArray(parsed)) {
    return NextResponse.json({ detail: "bad_json", message: "Invalid answer." }, { status: 400 });
  }
  const { token, ...answer } = parsed as Record<string, unknown>;
  const out = await sendLinkAnswer(typeof token === "string" ? token : "", answer);
  return NextResponse.json(out.body, { status: out.status, headers: { "cache-control": "no-store" } });
}
