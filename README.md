# TownScan

[![CI](https://github.com/Starlight-Tree/TownScan/actions/workflows/ci.yml/badge.svg)](https://github.com/Starlight-Tree/TownScan/actions/workflows/ci.yml)

English | [日本語](README.ja.md)

A chat app that looks at aerial photos of the south-western suburbs of Paris and finds buildings that may be new or rebuilt ("candidates"), and buildings with rooftop solar panels. It answers each question with a short text and one view: photos, a chart or a map. The app's screens and answers are in Japanese. A local prototype (not deployed): Next.js, an API in Go ([ADR 0005](docs/decisions/0005-api-in-go.md)), Postgres 17, and image models run on a GPU (a Mac, or a service such as Google Colab).

**Detection accuracy in this app's 12 areas has not been measured.** Do not read the candidate counts as construction statistics.

The closest measurement is a single test on 280 other places in the same département, using the same IGN photos (data not used for tuning; [plan, stage F4](docs/plan.md)). There were 41 new buildings and 67 "not detected in 2014" candidates, and 13 of them matched. Many new buildings are missed, and many candidates are wrong. By eye, the 12 areas also contain a road reported as a building, and neighbouring buildings merged into one large shape.

| Candidates on the map | A chat answer with photos from four years |
|---|---|
| <a href="docs/images/map.png"><picture><source media="(prefers-color-scheme: dark)" srcset="docs/images/map-dark.png"><img alt="Map tab: where the candidates are in the 12 analysed areas, with counts per class and the IGN attribution" src="docs/images/map.png"></picture></a> | <a href="docs/images/compare.png"><picture><source media="(prefers-color-scheme: dark)" srcset="docs/images/compare-dark.png"><img alt="Chat answer: a request for photos of a candidate in one area, a short reply in Japanese, and outlined photos of one building from 2014, 2018, 2021 and 2024" src="docs/images/compare.png"></picture></a> |

The photos on the right were picked as a clear example, a building going up on a car park; they are not typical of the detection quality. Map and photos in these images: [Plan IGN](https://www.data.gouv.fr/datasets/plan-ign) (last updated 2026-10-08) and [BD ORTHO](https://www.data.gouv.fr/datasets/bd-ortho-r) (last updated 2026-12-21) by IGN, Licence Ouverte 2.0.

## Features

- **A chat grounded in tool results.** Cards, charts and maps are drawn from the tool results as they are. The LLM (Claude Haiku 5.5) only picks a tool; the reply text is always written by code ([ADR 0022](docs/decisions/0022-claude-chat-model.md)). Out-of-scope questions are declined. A local run can use the Gemini free tier instead.
- **Three classes of candidates.** Each building extracted from the 2024 photo is checked against the 2014 photo.
  - "Not detected in 2014" (`confirmed_new`): no building was found in the 2014 photo.
  - "Possibly rebuilt" (`existing_omission`): there was a building in 2014, and a model that compares the two photos sees a change ([ADR 0021](docs/decisions/0021-rebuilt-candidates.md)).
  - "Undecided" (`uncertain`): neither can be said.
- **Photos from four years.** The 2014, 2018, 2021 and 2024 photos of one candidate side by side, with the first year the model detected it (not the year it was built; [ADR 0020](docs/decisions/0020-first-detected-year.md)). The map that shows the candidates can use any of the four years as its background.
- **Buildings with solar panels.** Counts the buildings where a model found panels in the 2024 photo, and outlines them on the photos and the map. You can also ask which candidates have panels. It does not count single panels or growth over time (ADR [0018](docs/decisions/0018-panel-answers.md), [0019](docs/decisions/0019-panel-candidates.md)).
- **An accuracy page that shows its limits.** For this app's photos it says "not measured" and makes up no numbers. Values measured on other data are shown apart, split into data used for tuning and data that was not. The extraction scale and threshold are fixed (how they were chosen: [ADR 0016](docs/decisions/0016-flair-hub-model.md)).
- **Optional Google sign-in.** The app works without it; only saved conversation history needs it.

## Development approach

**AI-assisted, spec-first development: exit criteria before code, and every decision in an ADR.**

- **Spec first:** each stage starts by writing its exit criteria in [docs/plan.md](docs/plan.md); the contract between the parts is [docs/spec-prototype.md](docs/spec-prototype.md).
- **Decisions and data terms:** each decision has an ADR, and the terms of the photos, labels and models are checked and recorded before use ([docs/decisions/](docs/decisions/)).
- **Verification:** `scripts/verify.sh` (pipeline, loader, contract, frontend), `scripts/test-go.sh`, and an eval of which tool the LLM picks ([evals/](evals/README.md)).

## Quick start

Needs Docker and Node 24.

```bash
scripts/dev-up.sh    # builds the frontend and starts db, api and web
```

- App: <http://127.0.0.1:3510>
- `data/` is not in Git (the photos are not redistributed), so a fresh clone starts with no candidates. The files a run needs are in [docs/spec-prototype.md](docs/spec-prototype.md) §4.1.
- An LLM key is required: `GEMINI_API_KEY` (free tier) or `ANTHROPIC_API_KEY` (paid). With the default settings the API does not start without one.
- Keep the key in Infisical (set `TOWNSCAN_INFISICAL_PROJECT_ID` for `dev-up.sh`) or in `.env`: see [ADR 0004](docs/decisions/0004-secrets-infisical.md). The Google sign-in values go in the same place.
- Google sign-in is optional and does not work in this setup: the only redirect URI registered with Google is `http://localhost:3500`, the dev container. To try it, start the app as in [Development](#development).
- Never change `BETTER_AUTH_SECRET` once it is set.

### Development

The API and the UI run as processes in the dev container (`.devcontainer/`); only the database is a separate container ([ADR 0023](docs/decisions/0023-dev-in-container.md)).

Run `scripts/dev-up.sh` (above) once first: it creates the database password in `.env`, and `devcontainer up` stops without it.

```bash
devcontainer up --workspace-folder .                               # on the host; or "Reopen in Container" in VS Code
TOWNSCAN_INFISICAL_PROJECT_ID=<project id> scripts/dev-start.sh watch    # on the host; runs scripts/dev.sh in the container
```

- App: <http://localhost:3500>, API: <http://localhost:8500/api/health>. Open `localhost`, not `127.0.0.1`, to sign in.
- `dev-start.sh` reads the secrets with the host's Infisical login and passes them only to `dev.sh`. Do not run `infisical login` inside the container.

## How it works

A question goes through the API's chat: the LLM picks one of nine tools (counts, comparison, list, photos, map, solar panel counts, accuracy, help, refusal), and the reply text and the cards are built from the tool's result.

The data comes from an offline pipeline, run on demand:

```mermaid
flowchart LR
    P["IGN photos (BD ORTHO)<br/>2014 / 2018 / 2021 / 2024"] --> C["Inference on a GPU<br/>buildings, change, solar panels"]
    C --> PP["pipeline/<br/>compare 2014 and 2024, 3 classes,<br/>first detected year, panels per building"]
    PP --> O["out/<br/>run.json, candidates.geojson,<br/>panels.geojson, eval.json"]
    O -->|"python -m pipeline.load"| DB[("Postgres 17")]
```

## Architecture

The API is written in Go ([`api/`](api/README.md)); analysis (the image model, diffing, evaluation, data loading) stays in Python. Why: [ADR 0005](docs/decisions/0005-api-in-go.md).

```mermaid
flowchart LR
    B[Browser] --> W["Next.js<br/>web (:3500)"]
    W -->|"/api/* forwarded"| A["Go API<br/>api (:8500)"]
    A -.->|"JWKS (optional sign-in)"| W
    A --> DB[("Postgres 17")]
    A -.->|"read-only: photo tiles"| D[("data/townscan")]
    B -->|"map tiles"| G["IGN tile service"]
```

The ports are those of the dev container; `compose.yaml` uses 3510 and 8510. By default (`LLM_PROVIDER=auto`) it uses Claude if `ANTHROPIC_API_KEY` is set, otherwise Gemini with `GEMINI_API_KEY`. The API is checked by the contract tests (`contract/`). Loading data is done in Python (`docker compose run --rm loader python -m pipeline.load …`).

### Environments

| Environment | Setup | Notes |
|---|---|---|
| Development | `scripts/dev-start.sh`: API and UI in the dev container, db in Docker Compose | Ports 3500 and 8500. Photo tiles and analysis results are read from `data/`, which is not in Git. |
| All in containers | `scripts/dev-up.sh`: Docker Compose (db, api, web) | Ports 3510 and 8510. For the quick start and for checking the images. Uses the same database. |
| Analysis | A GPU (NVIDIA or a Mac) and `pipeline/` | Three models run on demand; the results are loaded into Postgres with `python -m pipeline.load`. |
| Deployed | none | Not deployed. Where to publish (plan stage P7) is not decided. |

## Documentation

The documents are in Japanese.

### Start here

| Document | Contents |
|---|---|
| [docs/plan.md](docs/plan.md) | Plan, stages, exit criteria, pending decisions |

### Design

| Document | Contents |
|---|---|
| [docs/spec-prototype.md](docs/spec-prototype.md) | The contract: data files, DB, API, classes, evaluation, UI ([revision log](docs/spec-history.md)) |
| [docs/decisions/](docs/decisions/) | Decisions and reasons: data and terms (0001), direction (0002), chat LLM (0003, 0022), secrets (0004), Go API (0005), conversation history, screens and wording (0006–0013), new-building recall (0014), the move to France (0015), the extraction model (0016), solar panels (0017–0019), the first detected year (0020), rebuilt candidates (0021), running in the dev container and passing secrets (0023) |
| [CLAUDE.md](CLAUDE.md) | Rules for AI coding agents |

### Verification and records

| Document | Contents |
|---|---|
| [frontend/README.md](frontend/README.md) · [api/README.md](api/README.md) · [contract/README.md](contract/README.md) · [evals/README.md](evals/README.md) | Running, checks and details of each part |

## About this repository

A personal portfolio project, built to explore image recognition whose evaluation is honest about its limits, a chat whose numbers are checked against tool results, and a map UI for checking detections against photos. It contains no secrets (`.env` is outside Git).

Data and attribution:

- Photos and maps: [IGN](https://cartes.gouv.fr/cgu/) (BD ORTHO 2014, 2018, 2021 and 2024, Plan IGN), Licence Ouverte 2.0. The source is shown in the app.
- Area selection: the 12 areas were chosen where the validation split of [FOTBCD](https://huggingface.co/datasets/abdevd/FOTBCD) (by Abdelrrahman Moubane, [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/), built from IGN BD ORTHO and BD TOPO) has the most new buildings. This is a deliberately high-construction sample. FOTBCD images and labels are not part of the app.
- Building extraction model: [`IGNF/FLAIR-HUB_LC-A_RGB_swinbase-upernet`](https://huggingface.co/IGNF/FLAIR-HUB_LC-A_RGB_swinbase-upernet) by IGN (Licence Ouverte 2.0 / Etalab 2.0, last updated 2026-04-28).
- Change model: [HybridSiam-CD](https://github.com/abdelpy/FOTBCD-datasets) by the author of FOTBCD (code under MIT; built on Meta's DINOv3). The source does not state terms for the trained weights.
- Solar panel model: [`gabrielkasmi/bdappv-models`](https://huggingface.co/gabrielkasmi/bdappv-models) by Gabriel Kasmi (CC BY 4.0, last updated 2026-12-16), trained on [BDAPPV](https://zenodo.org/records/7358126) (CC BY 4.0, IGN photos) from the [3D-PV-Locator](https://github.com/kdmayer/3D-PV-Locator) weights (Mayer et al. 2022).

None of these is redistributed here; see ADR [0015](docs/decisions/0015-move-to-france.md), [0016](docs/decisions/0016-flair-hub-model.md), [0017](docs/decisions/0017-panel-model-and-data.md) and [0021](docs/decisions/0021-rebuilt-candidates.md).

## License

[MIT](LICENSE) (the code only; the data and the models keep their own terms)
