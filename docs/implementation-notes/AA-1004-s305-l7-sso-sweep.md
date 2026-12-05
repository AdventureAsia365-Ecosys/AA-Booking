# AA-1004 S305 lane l7-sso-sweep: Booking e2e run lines name the Identity Center profile

The tech lead's daily acc2 profile is `aa365-sso` (Identity Center, permission set AA-Admin) since S305; the MFA
IAM-user profile `aa365-admin` is the fallback. AA-CIS-Infra lets the Identity Center admin read the e2e mailbox in
the same wave, so the signed-in smoke and the e2e-writers run can use it.

## Decisions

- Run lines and comments only. The mailbox helper keeps using the ambient AWS credentials (`AWS_PROFILE` locally, the
  read-only reader role in a future CI job): forcing a profile in code would break a CI job that has env credentials.
- Backend comments that say "MFA admin role" (e2e owner, writer guard test) stay: they describe the mailbox rule and
  are still true for the fallback; the Infra CONTEXT carries the current reader list.

## Changed

- `frontend/e2e/signed-in/auth.setup.ts`, `frontend/e2e/signed-in/helpers/mailbox.ts`,
  `frontend/e2e/e2e-writers/writes.spec.ts`, `frontend/playwright.config.ts` (comments),
  `frontend/e2e/SIGNED-IN-SMOKE.md`, `CONTEXT.md` (one line).

## Tradeoffs

- None: text only.

## Should know

- Merge after the Infra PR of the wave is applied; until then `AWS_PROFILE=aa365-admin` still works.
- No test needed: comments and docs only.
