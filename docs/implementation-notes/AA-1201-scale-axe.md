# AA-1201 — the kit scale rules and axe in the staff admin

Slice of AA-1201 (S300 UI/UX audit M1 / M15). The kit core (tokens, the two scale rules, the axe ratchet
`ui/core/axe-gate.mjs`) came with the Kit Sync from AA-CIS-App; this slice switches them on in Booking.

## Decisions

- **Scale rules on** (`SCALE_RULES` in `frontend/eslint.config.mjs`) on page code (`app/**`) and the Booking
  components (`ui/booking/**`), like the other kit rules; the kit core copy and the shell stay out. The uses that
  existed are frozen in `frontend/eslint-suppressions.json`
  (`npx eslint --suppress-rule aa-kit/no-raw-font-size --suppress-rule aa-kit/no-raw-spacing`); the Booking codemod
  issue prunes them area by area.
- **`frontend/scripts/kit-new-rules.mjs`**, ported from AA-CIS-App: CI's "Suppressions do not grow" passes
  `--new-rules` for a rule this change switches on (on at the head, off at the base for every file listing it), so it
  starts its baseline once; every other rule only shrinks. Fails closed. The port reads the app folder from git
  (`rev-parse --show-prefix`), and the kit core folder is `ui/core`. Not in the kit core: it imports `eslint`, and the
  core imports no package.
- **Tailwind token classes**: `app/globals.css` `@theme` maps the productive scale as `text-type-caption / small / body
  / h3 / h2 / h1 / metric` (size + line height from `--aa-type-*` / `--aa-leading-*`). The `type-` prefix keeps them
  apart from the colour utility `text-body`. Spacing needs no mapping: Tailwind's 4 px scale classes are the kit steps.
  Nothing uses the classes yet, so no page changes.
- **Axe in the visual run**, not in the public smoke: the visual run already opens every staff page on the mocked API
  (fixtures, frozen clock), so its findings are deterministic and it gates in the merge queue, before main. Axe
  (`@axe-core/playwright` 4.14.1, exact pin, `axeRunOptions()` of the kit core) runs on every page x 1440 / 390 x light
  / dark, before the viewport grows for the PNG, not on the self-test plants and not on the deployed-host run (its
  signed-out paths redirect to /login). The visual workflow's step "Accessibility gate (axe)" runs
  `axe-gate.mjs check --strict`; Frontend Build's step "Accessibility baseline only shrinks (axe)" runs
  `axe-gate.mjs shrink` of the base file against the head.

## Changed

- `frontend/eslint.config.mjs`, `frontend/eslint-suppressions.json`, `frontend/scripts/kit-new-rules.mjs` (new),
  `frontend/lib/kitScaleRules.test.mjs` (new: the config, a bad and a good page, `newRules`), `frontend/app/globals.css`.
- `frontend/e2e/visual/axe.ts` (new), `frontend/e2e/visual/visual.spec.ts`, `frontend/e2e/visual/axe-baseline.json`
  (new), `frontend/package.json` + lock (`@axe-core/playwright`; `axe-core` 4.13.0 -> 4.14.1, shared with
  eslint-plugin-jsx-a11y).
- `.github/workflows/ci.yml` (`--new-rules`, the shrink step), `.github/workflows/visual.yml` (the gate step, the axe
  records in the artifact).

### Baselines (S306)

| Rule | Frozen | |
|---|---|---|
| `aa-kit/no-raw-font-size` | 723 | 141 files in all |
| `aa-kit/no-raw-spacing` | 27 | |

| Axe pages | Clean | Findings |
|---|---|---|
| 208 (52 pages x 1440 / 390 x light / dark) | 10 | 573: label-content-name-mismatch 502, color-contrast 63, aria-allowed-attr 4, aria-prohibited-attr 4 |

Seeded from a full local run of the visual projects (`next build`, mocked API) and checked again (`check --strict`: 0
new, 0 fixed) on a second run of six pages.

## Tradeoffs

- The axe gate covers the pages the queue run opens (the changed pages; a ui / lib / shell change = every page); a page
  the change does not touch is not re-checked. That is the visual run's own scope.
- Most findings are one shared pattern (icon buttons whose `aria-label` does not contain their visible text) repeated
  on every page; one fix in the shell or a shared component clears hundreds of entries at once.

## Should know

- After a fix: dispatch the visual run (or run it locally: `npm run build && KIT_GALLERY=1 VISUAL_GALLERY=1 npx
  playwright test --project=visual-1440 --project=visual-390`), then `node ui/core/axe-gate.mjs update --baseline
  e2e/visual/axe-baseline.json --results e2e/visual/results/a11y` and commit the smaller file.
- A new page in `e2e/visual/pages.ts` with a finding fails the gate (`--strict`) until its entry is seeded with
  `update` in the same PR.
- `VISUAL_AXE=0` skips the recording locally.
- No new threshold or setting: the WCAG levels and impacts are the conformance target; the baselines are code-health
  ratchets.
