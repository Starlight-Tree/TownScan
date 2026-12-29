# CLAUDE.md

Rules for AI agents working on TownScan: an app that detects new-building candidates, building by building, from IGN aerial photos (2014 and 2024) of the south-west Paris suburbs (12 areas of département 92), and answers questions about them in chat ([ADR 0015](docs/decisions/0015-move-to-france.md)). A course project for an AI school.

- Each answer is a short text plus one view (map, chart, photo, etc.) ([ADR 0013](docs/decisions/0013-one-view-per-answer.md)).
- A later phase adds counting buildings that have rooftop solar panels, combined with the new-building candidates ([docs/plan.md](docs/plan.md) §4.2).
- A satellite layer (Google Earth Engine) that hints at wide-area change is a later extension; whether to build it is undecided.

## Read before implementing

- [docs/plan.md](docs/plan.md): canonical plan (phases, exit criteria, pending decisions; the move to France is §4.1)
- [docs/spec-prototype.md](docs/spec-prototype.md): canonical spec. Revision log: [docs/spec-history.md](docs/spec-history.md)
- `docs/decisions/`: one decision per file; which are still in force: [docs/decisions/README.md](docs/decisions/README.md). Never rewrite a decision, its reasons or its numbers (tidying the wording is fine).

## Layout and checks

| Path / command | What it is |
|---|---|
| `pipeline/` | Post-processing after inference, 3-class classification, evaluation, DB loader |
| `api/` | Go API, Postgres, chat |
| `frontend/` | Next.js |
| `scripts/dev-start.sh` | Starts the app for development. Run on the host; it runs `scripts/dev.sh` (UI 3500, API 8500) in the dev container with the secrets from Infisical. `watch` swaps Go and UI code on save; without it, the UI is the production build ([ADR 0023](docs/decisions/0023-dev-in-container.md)) |
| `scripts/dev-up.sh` | Starts everything in containers (`compose.yaml`; UI 3510, API 8510; no Google sign-in). It loads `fr2` at the end, and the database is shared, so the development UI switches to `fr2` too |
| `scripts/verify.sh` | Checks: repo, pipeline, loader, contract, frontend. **Go tests are not included** |
| `scripts/test-go.sh` | Go tests. Run it with no arguments after changing `api/` |
| `scripts/evals.sh` | Measures whether Claude picks the expected tool for each question (paid API; [evals/README.md](evals/README.md)). After changing the instructions (`api/internal/chat/prompt.go`) or the tools, get approval and rerun |

- **CI runs only `verify.sh repo`.** A green CI does not mean the tests pass.

## Rules

- Spec first: at the start of a phase, write its exit criteria (runnable checks) in `docs/plan.md`, then implement. Build the evaluation (P2) first and do not let the metrics drop.
- Check data terms first: confirm the licence of images and labels on the official page before using them, and record it in an ADR. Never commit `data/` (no redistribution).
- Get approval before any real (billed) API call, external write, or new service, language or DB (PostGIS included); state the item count, number of calls and estimated cost first.
- Never read `.env` or `backups/`. Never display, log or commit their values.
- `scripts/dev-up.sh` creates `BETTER_AUTH_SECRET` once. Never change it afterwards (it is used for the DB signing keys `auth_jwks` and to encrypt Google tokens).
- Secrets live in Infisical (project `townscan`, env dev; [ADR 0004](docs/decisions/0004-secrets-infisical.md)); `.env` is the fallback path. The user registers `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET` and `GEMINI_API_KEY` on their own terminal with `scripts/login-secrets.sh`; never read the values. Never run `infisical login` inside the dev container (it would expose other projects' secrets).
- After a change, run the checks for what you touched before reporting. Never report something unverified as verified.
- For any "latest trend" claim, add one line saying whether it is general knowledge or researched in this session.

## Chat answers

Code: `api/internal/chat/`.

- The LLM only picks one tool and its arguments. Code builds every reply text (`text.go`); text written by the LLM is never returned ([ADR 0022](docs/decisions/0022-claude-chat-model.md)).
- Numbers come only from tool result values. The UI draws results (counts, tables, maps, etc.) as they are. Refuse out-of-scope questions; the refusal text is fixed per topic (`refusalTopics` in `results.go`).
- The instructions (`prompt.go`) and tool definitions (`DefaultRegistry` in `tools.go`) are shared by Claude and Gemini.

## LLM provider

- Production (Cloud Run) and evals: Claude Haiku 5.5 with the paid key. The local UI: Claude if `ANTHROPIC_API_KEY` is set, otherwise Gemini with the free key (`LLM_PROVIDER=auto`). A failure returns 502, with no fallback to the mock.
- Users never use the mock. It is only for contract checks, tests and the agent's own verification.
- Never switch by hand. Use `scripts/with-mock-llm.sh <command>`: it returns to the real LLM and confirms `llm` whether the command ends, fails or is interrupted. It switches only the `compose.yaml` API, so point the command at 8510; 8500 stays on the real LLM.
- Look at `llm` (in `/api/health`) before checking the UI.
- The hooks in `scripts/hooks/` (tested by `scripts/hooks/test-hooks.sh`) are a guard, not a complete defence.

## Code languages (ADR 0005)

- UI: TypeScript. Analysis (image recognition, evaluation, diff, GEE, data loading): Python. **API: Go.**
- Never implement the same API or business logic in more than one language.
- Config-file JavaScript (`*.mjs`) is the allowed exception; add no other new JavaScript.
- Do not change or delete existing files without permission just to unify the language.
- Do not delete a mock or a check until its replacement passes the same verification.
- A new language, runtime, service or dependency needs approval first: state the purpose, alternatives and impact.

## Wording

- Call the results 「候補」 overall. Never assert 「新築」. Call GEE results 「変化の当たり」.
- The UI has three classes, 「2014 年は未検出」, 「建て替えの候補」 and 「未判定」 (per item: 「端のため未判定」「要確認」). They state what the model observed ([ADR 0011](docs/decisions/0011-class-labels-by-observation.md); years and number of classes: ADR 0015).
- A building also detected in the 2014 photo is a candidate only if the model that compares the two photos sees it as changed: 「建て替えの候補」, key `existing_omission` ([ADR 0021](docs/decisions/0021-rebuilt-candidates.md)). Never assert that it was rebuilt; say 「可能性がある」.
- Do not show classes inside an answer. Show them in the expanded-view map and chart, the candidate details and the accuracy screen.
- In the text of a count filtered by class, write 「モデルが 2014 年の写真では見つけていない候補」「建て替わった可能性がある建物の候補」「判定できていない候補」 instead of the class name (ADR 0013). Class names remain in the titles of class-filtered lists and in the comparison sentence of answers based on another analysis result.

## Environment

- Develop in the dev container (`.devcontainer/`, Compose-based: `dev` plus the `db` of `compose.yaml`; dedicated volume `townscan-claude-config`). Python 3.13, Node 24 and Go 1.26.10 (version sources: `.python-version`, `.node-version`, `api/go.mod`).
- Host only: creating and rebuilding the container (`devcontainer up --workspace-folder .`), Chrome, human logins, and the checks that start containers (`test-go.sh`, `evals.sh`, `verify.sh loader` and `contract`, `with-mock-llm.sh`).
- Inside the container, `.devcontainer`, `compose.yaml`, `.git/hooks`, `.git/config` and `.claude` (except `handoff`) are read-only: change them on the host. `git config` and `git push -u` also fail inside.
- First use: log in to `claude` inside the container (the volume is created empty).
- Python environment: run `scripts/setup-dev.sh` inside the container (venv `~/.venvs/townscan`; rerun after recreating the container).
- Run and check with `devcontainer exec --workspace-folder . bash -lc '~/.venvs/townscan/bin/python …'` or `scripts/verify.sh`. Run `scripts/verify.sh frontend` inside the container.
- While the Claude session is on the host, write code changes to the host working tree (the same files the container sees) and run them inside the container. Whether to move to a container session (VS Code "Reopen in Container", then log in to `claude`) is the user's decision.

## Git

- Conventional Commits (`type(scope): imperative English summary`, subject at most 72 characters). One logical change per commit.
- Stage by path; never use `git add -A` or `git add .`.
- Show `git diff --staged` before committing. Push, `git reset` and `git restore` need approval for each operation. Never force push.

## Languages

- `CLAUDE.md` files: English, under 150 lines each.
