# Pushpak Viman: workflow builder

The browser app for Pushpak Viman's workflows. Design a workflow on a canvas, test it, compare versions, publish, put it live, and chat with it. It talks to the Python engine one folder up, through `/v1/builder` and `/v1/chat` only.

> **There is no sign-in.** Anyone who can open this app or reach the builder API can change and publish workflows. Run it on your own machine, or put it behind an authenticating proxy that you manage. Never expose it, or engine-api, straight to a network you do not trust.

The engine helps: its builder API answers this machine only, and trusts at most one proxy, by address (see [Docker](#docker)).

## Run from source

You need Node 22 or later, [uv](https://docs.astral.sh/uv/) and Docker (for Postgres).

```bash
cd builder-ui
npm ci
npm run backend:start          # throwaway Postgres, migrations, demo graphs, engine-api on :18110, worker, mock API
VITE_ENGINE_API=http://127.0.0.1:18110 npm run dev        # http://127.0.0.1:5173/
npm run backend:stop
```

`scripts/dev-backend.sh` lists its settings (ports, names, `BUI_GRAPHS`). It never touches the development database. To use an engine-api that already runs, start only `npm run dev` and name it with `VITE_ENGINE_API` (default `http://127.0.0.1:8080`).

The script also starts the engine's worker, which runs the tests an author asks for. Logs are in `.backend/`.

### Previews

A test chat runs any version, or the draft, in a mock world. It needs three things on engine-api:

- `RE_BUILDER__PREVIEW_WORLDS=simulator.preview:create` (the script above sets it)
- `GOOGLE_API_KEY` in the repo root's `.env`, for the model
- one engine-api process: a preview lives in that process's memory, so with more workers some requests answer 404

## Docker

The repo root's `docker compose up` builds this folder's [`Dockerfile`](Dockerfile) with the rest of the system. nginx ([`nginx.conf`](nginx.conf)) serves the built app and proxies `/v1/` to engine-api on the same origin. engine-api trusts this one proxy by its address, so `nginx.conf` must keep doing three things: set `X-Builder-Peer` to the peer it saw, drop `Forwarded`, `X-Forwarded-*` and `X-Real-IP`, and pass the browser's own `Host`.

To add sign-in, put your own proxy on the same machine in front of this nginx and keep the published port on `127.0.0.1`. The engine still refuses any address but this machine's, so your proxy must rewrite two headers on every request it lets through: `Host` to `127.0.0.1:8088`, and `Origin`, when the browser sent one, to `http://127.0.0.1:8088`. That turns off the engine's own cross-site check, so your proxy must first refuse requests whose `Origin` is not your public address.

## Pages

| Path                                   | Page                                                                                                     |
| -------------------------------------- | -------------------------------------------------------------------------------------------------------- |
| `/`                                    | Workflow library                                                                                         |
| `/new`                                 | New workflow, from a template, a copy or a file                                                          |
| `/graphs/:id`                          | One workflow: versions, history, take offline                                                            |
| `/graphs/:id/v/:version`, `…/tests`    | A version on the canvas, and its tests (read only)                                                       |
| `/graphs/:id/diff?a=1&b=2`             | Two versions, or a version and the draft (`b=draft`)                                                     |
| `/graphs/:id/draft`                    | The draft: canvas, settings, tests, publish                                                              |
| `/live`                                | What customers reach today                                                                               |
| `/chat?target=…`                       | Test chat: a version (`restart_instance@1`), a draft, or `orchestrator` for the live workflows together  |
| `/live-chat`, `/live-chat/new`         | Chats saved with a view-only link, and a full-screen chat with the live workflows as a demo customer     |
| `/live-chat/saved/:id`                 | A saved chat: its link, trace and download; rename or delete it                                          |
| `/s/:token`                            | What a view-only link shows: the words, outside the console. It opens on this computer only (no sign-in) |
| `/conversations`, `/conversations/:id` | Every chat with the live workflows: search and filters, then one chat's transcript, workflows and trace  |
| `/connections`                         | Installed connectors, read only                                                                          |
| `/help`                                | The guide                                                                                                |

## Checks

```bash
npm run check        # format, lint, layer rule, types
npm test             # unit tests (no backend)
npm run build
```

The end-to-end specs in `tests/e2e` need a backend with the test graphs, and Google Chrome:

```bash
npm run backend:stop
BUI_GRAPHS=fixtures npm run backend:start
npm run e2e
```

The specs share the backend, so they run one at a time. To run shards side by side, start one backend per shard (`BUI_PG_PORT`, `BUI_API_PORT` and the other settings in `scripts/dev-backend.sh`) and run each `--shard=1/3` from its own copy of this folder (Vite allows one dev server per folder) with its own `E2E_PORT` and `E2E_ENGINE_API`.

Without `GOOGLE_API_KEY` the backend gets a placeholder key and calls no model. The specs that need a real reply are tagged `@gemini` and are skipped, saying so; set the key for both the backend and `npm run e2e` to run them. `npx playwright test --grep @gemini --list` lists them.

## Checked-in files that are generated

| Command                  | Writes                                                                                                     | From                                                                                                                 |
| ------------------------ | ---------------------------------------------------------------------------------------------------------- | -------------------------------------------------------------------------------------------------------------------- |
| `npm run build:fixtures` | `tests/fixtures/graphs/`, `tests/fixtures/demo/`, the catalog fixtures, `tests/fixtures/engine/codes.json` | the YAML in `tests/fixtures/engine/` and the demo graphs in `../graphs/`, with the engine's own compiler (no server) |
| `npm run gen:api`        | `src/shared/api/builder/schema.d.ts`, `schema-wire.ts`                                                     | engine-api's `/openapi.json`                                                                                         |
| `npm run gen:chat-api`   | `src/pages/chat/api/chat-schema.d.ts`, `chat-schema-wire.ts`                                               | the same                                                                                                             |

After the engine's node types, catalog, checks or API change, one command writes all of them; it needs no server:

```bash
npm run regenerate        # ENGINE_DIR=/path/to/repo reads another checkout of the engine
```

On their own, the two `gen` commands read a running engine-api (`ENGINE_API`), or a saved document (`OPENAPI_FILE`).

## How the code is laid out

Layers under `src`, each importing only from those below it (`npm run lint:layers` checks): `app` → `pages` → `features` → `entities` → `shared`. A slice is used through its `index.ts`.

- Graph rules live in `src/entities/flow/model` as pure TypeScript. Only `src/features/flow-canvas` imports `@xyflow/react`.
- `src/shared/api/builder` and `src/pages/chat/api` are the only code that calls the engine. Answers are checked against the generated schemas as they arrive.
- The engine is the source of truth. The browser keeps the open draft's working copy and display preferences.
- Every POST, PUT and DELETE to `/v1/builder` sends `X-Builder-Client: builder-ui`; a draft save sends `If-Match` with the draft's `ETag`.

Third-party code and fonts: [`THIRD_PARTY_NOTICES.md`](THIRD_PARTY_NOTICES.md).
