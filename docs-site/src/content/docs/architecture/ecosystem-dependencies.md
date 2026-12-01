---
title: Ecosystem Components & Dependencies
description: Component registry, monorepo dependency graph, and main-vs-develop status for the Astromesh ecosystem
---

This page tracks the **components that make up the Astromesh ecosystem**, how they relate to each other, and the **dependency graph between the packages in the monorepo**. It is kept in sync with [`docs/ECOSYSTEM_DEPENDENCIES.md`](https://github.com/monaccode/astromesh/blob/main/docs/ECOSYSTEM_DEPENDENCIES.md) in the repository.

:::tip
For the high-level introduction to the ecosystem, see [The Astromesh Ecosystem](/astromesh/getting-started/ecosystem/). This page focuses on the package-level dependency graph and release state.
:::

## 1. Component registry

### 1.1 Packages inside this monorepo

These directories ship from this repository on their own tags and versions.

| Component | Package | Directory | Version | Version source | Min Python / Runtime |
|-----------|---------|-----------|---------|----------------|----------------------|
| **Core Runtime** | `astromesh` | `astromesh/` | `0.76.0` | `astromesh/__init__.py` | Python 3.12 |
| **Glyph** | `astromesh-glyph` | `astromesh-glyph/` | `0.1.3` | `astromesh_glyph/__init__.py` | Python 3.12 |
| **ADK** | `astromesh-adk` | `astromesh-adk/` | `0.7.1` | `astromesh_adk/__init__.py` | Python 3.12 |
| **CLI** | `astromesh-cli` | `astromesh-cli/` | `0.4.1` | `astromesh_cli/__init__.py` | Python 3.12 |
| **Node** | `astromesh-node` | `astromesh-node/` | `0.1.10` | `src/astromesh_node/__init__.py` | Python 3.12 |
| **Orbit** | `astromesh-orbit` | `astromesh-orbit/` | `0.4.4` | `astromesh_orbit/__init__.py` | Python 3.12 |
| **Forge** | `astromesh-forge` | `astromesh-forge/` | `0.29.1` | `package.json` | Node 22.12 |
| **Docs site** | `docs-site` | `docs-site/` | `0.1.0` | `package.json` | Node (site build) |
| **VS Code extension** | `vscode-extension` | `vscode-extension/` | `0.1.0` | `package.json` | Node (build) |
| **Native extension** | `astromesh-native` | `native/` | `0.1.0` | `Cargo.toml` | Rust |

One column and not two: this table used to carry a `main` and a `develop` version side by
side, from when `develop` was the integration branch. It is not one any more — see
[section 4](#4-branches-and-release-flow).

### 1.2 Satellite repositories

These components are part of the Astromesh ecosystem but live in their own repositories. Their versions are recorded in `docs-site/src/data/ecosystem.ts`, which feeds the ecosystem map, release ledger, and status board on the documentation site.

| Component | Repository | Current version | Ecosystem group | Status |
|-----------|------------|-----------------|-----------------|--------|
| **Cortex** | [`astromesh-cortex`](https://github.com/monaccode/astromesh-cortex) | `0.29.0` | Author | Shipped |
| **Leia** | [`astromesh-leia`](https://github.com/monaccode/astromesh-leia) | `0.13.0` | Author | Shipped |
| **Orrery** | [`astromesh-orrery`](https://github.com/monaccode/astromesh-orrery) | `0.1.0` | Author | Shipped (build from source) |
| **SDD** | [`astromesh-sdd`](https://github.com/monaccode/astromesh-sdd) | `0.1.0` | Author | Shipped |
| **RAG** | [`astromesh-rag`](https://github.com/monaccode/astromesh-rag) | `0.1.0` | Execute | Shipped ([PyPI](https://pypi.org/project/astromesh-rag/)) |
| **Context** | [`astromesh-context`](https://github.com/monaccode/astromesh-context) | `0.1.0` | Execute | Shipped ([PyPI](https://pypi.org/project/astromesh-context/)) |
| **A2A** | [`astromesh-a2a`](https://github.com/monaccode/astromesh-a2a) | `0.1.1` | Reach | Shipped ([PyPI](https://pypi.org/project/astromesh-a2a/)) |
| **Herald** | [`astromesh-herald`](https://github.com/monaccode/astromesh-herald) | `0.16.0` | Reach | Shipped |
| **OS** | [`astromesh-os`](https://github.com/monaccode/astromesh-os) | `0.13.8` | Ship | Shipped |
| **Prisma** | [`astromesh-prisma`](https://github.com/monaccode/astromesh-prisma) | `0.2.1` | Ship | In development |
| **Nexus** | [`astromesh-nexus`](https://github.com/monaccode/astromesh-nexus) | `0.31.4` | Operate | Shipped |
| **Nebula** | [`astromesh-nebula`](https://github.com/monaccode/astromesh-nebula) | `0.1.0` | Models | Preview |

## 2. Dependency graph (monorepo)

The core runtime sits at the center. Every Python package that needs to run agents declares a runtime dependency on `astromesh`. Optional extras on the core pull in `astromesh-glyph` for the `glyph` orchestration pattern.

```mermaid
flowchart TB
    subgraph author["Author"]
        adk["astromesh-adk"]
        forge["astromesh-forge"]
    end

    subgraph runtime["Runtime"]
        core["astromesh"]
        glyph["astromesh-glyph"]
    end

    subgraph ship["Ship"]
        cli["astromesh-cli"]
        node["astromesh-node"]
    end

    subgraph operate["Operate"]
        orbit["astromesh-orbit"]
    end

    adk -->|>=0.71.0| core
    cli -->|>=0.71.0| core
    node -->|>=0.60.0| core
    node -->|>=0.3.1| cli
    core -->|">=0.1,<0.2"| okf["astromesh-okf"]
    core -.optional: extra glyph.->|>=0.1.1| glyph
    orbit -.plugin for.-> cli
```

### 2.1 Detailed dependency matrix

| Consumer package | Declared dependency | Minimum version | Notes |
|------------------|---------------------|-----------------|-------|
| `astromesh-adk` | `astromesh` | `>=0.71.0` | Editable path source in the monorepo (`..`) |
| `astromesh-cli` | `astromesh` | `>=0.71.0` | Editable path source in the monorepo (`..`) |
| `astromesh-node` | `astromesh` | `>=0.60.0` | Editable path source in the monorepo (`..`) |
| `astromesh-node` | `astromesh-cli` | `>=0.3.1` | Editable path source (`../astromesh-cli`) |
| `astromesh` | `astromesh-okf` | `>=0.1,<0.2` | Base dependency: the core imports it for `spec.knowledge.bundle` and the `kb_*` tools. Published on PyPI, not a path source |
| `astromesh` | `astromesh-glyph` | `>=0.1.1` | Optional extra only (`astromesh[glyph]`); editable path source in the monorepo |

These are the floors the packages actually declare, read from their `pyproject.toml`. They
are not decorative: a floor that lags reality lets `uv` resolve a runtime too old for the
feature a package depends on, and the failure shows up as behaviour that silently does
nothing rather than as a resolution error.

### 2.2 Plugin wiring

- `astromesh-cli` exposes the `astromeshctl.plugins` entry point.
- `astromesh-node` registers `node = astromesh_node.cli.plugin:register`.
- `astromesh-orbit` registers `orbit = astromesh_orbit.cli:register`.

This means `astromesh-node` and `astromesh-orbit` extend the same CLI binary (`astromeshctl`) when they are installed alongside `astromesh-cli`.

## 3. How the components relate

### 3.1 Authoring layer

All authoring tools produce the same agent spec that the core runtime understands:

- **ADK** — Python decorators + project CLI. Generates YAML under the hood.
- **Forge** — Browser-based visual builder, served by the node at `/forge`.
- **Cortex** — Desktop IDE (own repo).
- **Leia** — Natural-language operations plugin for Claude Code (own repo).

### 3.2 Execution layer

- **Core Runtime** — Loads YAML agents, routes roles to models, runs orchestration patterns, manages memory/tools/guardrails.
- **Glyph** — Optional action-language pattern inside the runtime. Requires the `glyph` extra or a local editable install.
- **OKF** (own repo, `astromesh-okf`) — The Open Knowledge Format reader behind `spec.knowledge.bundle`, as a standalone library for other frameworks. Depends only on PyYAML. Since core 0.69.0 the core depends on it (`astromesh-okf>=0.1,<0.2`) instead of carrying its own reader.
- **RAG** (own repo, `astromesh-rag`) — Retrieval-augmented generation library: splitters, embedders, vector indexes, BM25, fusion, rerankers and four retrieval patterns, loadable from `kind: RAGPipeline` YAML. Extracted from the core's RAG module; depends only on PyYAML, every model and database is an optional extra. The core does not depend on it today.
- **Context** (own repo, `astromesh-context`, shipped) — Context-window assembly: one token budget across sources, calibrated selection, cache-stable ordering, a compactor and a tool-result offloader, and an eval. Depends only on PyYAML, with RAG and OKF as optional extras. The core does not depend on it.
- **A2A** (own repo, `astromesh-a2a`) — A2A 1.0 client and server, policy-first: host allowlist, size and time caps, untrusted-output wrapping, with adapters for LangChain/LangGraph, CrewAI, smolagents and MCP. It depends on the official `a2a-sdk` and has no dependency on the core. The core depends on it only through the optional extra `astromesh[a2a]` ([`type: a2a` tools](/astromesh/a2a/astromesh-tools/), core 0.74.0+), and the ADK through `astromesh-adk[a2a]` (`remote_a2a()`, 0.7.0); Nexus [serves published agents over A2A](/astromesh/nexus/a2a-server/) since 0.27. See [A2A](/astromesh/a2a/introduction/).
- **SDD** (own repo, `astromesh-sdd`) — Spec-Driven Development skills and Claude Code plugin for coding agents. No code dependency on the core or any other component: it is Markdown skills, two installers and a validator.

### 3.3 Reach layer

- **Herald** (own repo) — Communications gateway. Inbound WhatsApp messages invoke agents; agents reach people back through the same outbox. Herald sits in front of Nexus, not the runtime directly.
- The core runtime also has a built-in WhatsApp channel adapter for self-hosted deployments.

### 3.4 Ship layer

- **Node** — Native system service installer/deb/rpm/pkg/Windows service.
- **OS** (own repo) — Immutable Linux appliance image.
- **Orbit** — Terraform-based cloud infrastructure (GCP first).
- **Prisma** (own repo, in development) — Reconciles agent specs into cloud-managed AI primitives instead of running the runtime.

### 3.5 Operate layer

- **CLI** — `astromeshctl`, the terminal interface to a node.
- **Nexus** (own repo) — Multi-tenant control plane: publishes agents, dispatches runs, meters and bills.

### 3.6 Models layer

- **Nebula** (own repo) — Open-model foundry that trains, gates, and publishes the models the runtime routes to.

## 4. Branches and release flow

**`main` is the branch.** `origin/HEAD` points at it, every release tag since `v0.46.0` was
cut on it, and the documentation site publishes from it.

`develop` still exists and is **not used**: it sits behind `main` and has nothing of its
own. It was the integration branch until the repository moved, and for a while the way to
publish the docs was to back-merge `main` into `develop` by hand — the docs workflow was
still watching that branch. When nobody remembered, the site stayed on the 2026-08-28 build
for eleven days and three releases while `main` moved on, and nothing said so. The workflow
now triggers on `main`.

### 4.1 What the v0.45.0 → v0.55.0 run carried

Each is described in full in [`CHANGELOG.md`](https://github.com/monaccode/astromesh/blob/main/CHANGELOG.md):

| Version | What landed |
|---------|-------------|
| `0.46.0` | `praxis_alcaldia` — the municipal-revenue vertical joins the integration catalog. |
| `0.46.1` / `0.46.2` | `mi_cuenta` also returns the day's rate; the runtime stops re-prefixing a `session_id` that Nexus already namespaced. |
| `0.47.0` | An integration handler can know **who is writing** — the caller's identity reaches the handler instead of being dropped at the boundary. |
| `0.48.0` | ReAct groups the tool calls of one response into a single assistant message instead of repeating the reasoning; the `llm.complete` span carries `cached_tokens`, so the context cache can be measured rather than assumed. |
| `0.49.0` | `praxis.obtener_record` — an agent can follow a relation. `buscar_records` filters on **declared** fields and `id` is a system column, so `id:eq:<uuid>` came back `422`; without a way to read by id an agent duplicated a record instead of failing. |
| `0.50.0` | Price rows for `kimi-k2.7-code`, `kimi-k2.7-code-highspeed` and `kimi-k3`. `estimated_cost()` returns `0.0` for a model it does not know, so an agent pointed at `kimi-k3` ran perfectly and reported no cost at all. |
| `0.51.0` / `0.51.1` | `spec.prefetch` — read-only lookups run before the LLM, so the model starts with the facts instead of spending a turn fetching them. A `when` with a syntax error used to kill every prefetch entry, not just its own. |
| `0.52.0` | `praxis_lca` joins the integration catalog, thirteen actions. |
| `0.52.1` / `0.52.2` | An integration handler learns **who is writing**; it stops receiving the run's credentials along with it. `praxis_lca` records a "no" to the membership offer. |
| `0.53.0` | `conocimiento` — the tenant's knowledge base as an integration, so an agent can search the documents its tenant uploaded. |
| `0.54.0` | `usage.by_model[].tokens_cached` — the input the provider served from cache, per model. The runtime already measured it; now the breakdown reports it, so a biller can discount it. |
| `0.55.0` | An agent called as a tool returns its **answer**, not its whole run. Its `steps` and `trace` used to be stringified into the caller's history: about 13,000 extra input tokens per call, paid again on every later turn of the caller's loop. |

### 4.2 Release flow

1. Update `CHANGELOG.md` under the new version's heading.
2. Bump `astromesh` — `pyproject.toml` (**two** places: `project.version` and
   `[tool.commitizen] version`, which is not in `version_files` and does not move on its
   own) and `astromesh/__init__.py`. `tests/test_version_coherente.py` compares the three.
3. Re-lock **all three** `uv.lock` files — root, `astromesh-cli/` and `astromesh-node/`.
   The sub-packages depend on the root and their jobs run `uv sync --locked`, so a stale
   lock turns jobs red that have nothing to do with the change.
4. Push `main`, then push the tag `vX.Y.Z`.

The tag fires **two independent publications** — Docker Hub (`Release`) and PyPI
(`Release PyPI`) — and one can fail while the other succeeds. PyPI additionally gates on
`pyproject.toml` and `astromesh/__init__.py` agreeing. Check both before calling a release
done: `v0.50.0` published its image and failed on PyPI, leaving the package split across
registries until the job was re-run.

## 5. Keeping this page current

When a package version changes:

1. Update its version in the package's own `pyproject.toml` / `package.json` / `Cargo.toml` and its `__init__.py`.
2. Update `docs-site/src/data/ecosystem.ts` (the source of truth for the site map and release ledger).
3. Update `docs/ECOSYSTEM_DEPENDENCIES.md` in the repository root.
4. Update this page if the prose description of a component changed.
