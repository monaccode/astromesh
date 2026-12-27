# Astromesh Ecosystem — Components, Relations, and Dependencies

This document tracks the **components that make up the Astromesh ecosystem**, how they relate to each other, and the **dependency graph between the packages in this monorepo**. It is meant to be kept in sync with:

- The high-level [Ecosystem page](https://monaccode.github.io/astromesh/getting-started/ecosystem/) on the documentation site.
- The technical [Ecosystem Components & Dependencies](https://monaccode.github.io/astromesh/architecture/ecosystem-dependencies/) page on the documentation site.

> **Versioning rule:** This is a monorepo of independently versioned packages. A release of the core runtime does **not** bump any other package unless that package itself changed. Each package carries its own changelog and its own tag.

---

## 1. Component registry

### 1.1 Packages inside this monorepo

These directories ship from this repository on their own tags and versions.

| Component | Package | Directory | Version | Version source | Min Python |
|-----------|---------|-----------|---------|----------------|------------|
| **Core Runtime** | `astromesh` | `astromesh/` | `0.77.0` | `astromesh/__init__.py` | 3.12 |
| **Glyph** | `astromesh-glyph` | `astromesh-glyph/` | `0.1.3` | `astromesh_glyph/__init__.py` | 3.12 |
| **ADK** | `astromesh-adk` | `astromesh-adk/` | `0.7.1` | `astromesh_adk/__init__.py` | 3.12 |
| **CLI** | `astromesh-cli` | `astromesh-cli/` | `0.4.1` | `astromesh_cli/__init__.py` | 3.12 |
| **Node** | `astromesh-node` | `astromesh-node/` | `0.1.10` | `src/astromesh_node/__init__.py` | 3.12 |
| **Orbit** | `astromesh-orbit` | `astromesh-orbit/` | `0.4.4` | `astromesh_orbit/__init__.py` | 3.12 |
| **Forge** | `astromesh-forge` | `astromesh-forge/` | `0.29.1` | `package.json` | Node 22.12 |
| **Docs site** | `docs-site` | `docs-site/` | `0.1.0` | `package.json` | Node (site build) |
| **VS Code extension** | `vscode-extension` | `vscode-extension/` | `0.1.0` | `package.json` | Node (build) |
| **Native extension** | `astromesh-native` | `native/` | `0.1.0` | `Cargo.toml` | Rust |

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

---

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

These are the floors the packages actually declare, read from their `pyproject.toml`.

### 2.2 Plugin wiring

- `astromesh-cli` exposes the `astromeshctl.plugins` entry point.
- `astromesh-node` registers `node = astromesh_node.cli.plugin:register`.
- `astromesh-orbit` registers `orbit = astromesh_orbit.cli:register`.

This means `astromesh-node` and `astromesh-orbit` extend the same CLI binary (`astromeshctl`) when they are installed alongside `astromesh-cli`.

---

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

---

## 4. Branches and release flow

**`main` is the GitHub default branch.** `origin/HEAD` points at it, release tags are cut
from the history that reaches it, and the documentation site publishes from it.

`develop` is the day-to-day integration branch: feature PRs land there, and `main` moves
when that history is synced for a release. The docs workflow triggers on `main`, so a
change that is only on `develop` does not republish the public site.

### 4.1 Releases v0.46.0 → v0.50.0

| Version | What landed |
|---------|-------------|
| `0.46.0` | `praxis_alcaldia` — the municipal-revenue vertical joins the integration catalog. |
| `0.46.1` / `0.46.2` | `mi_cuenta` also returns the day's rate; the runtime stops re-prefixing a `session_id` Nexus already namespaced. |
| `0.47.0` | An integration handler can know who is writing. |
| `0.48.0` | ReAct groups one response's tool calls into a single assistant message; `llm.complete` carries `cached_tokens`. |
| `0.49.0` | `praxis.obtener_record` — an agent can follow a relation instead of duplicating a record. |
| `0.50.0` | Price rows for `kimi-k2.7-code`, `kimi-k2.7-code-highspeed` and `kimi-k3`. |

### 4.2 Release flow

1. Update `CHANGELOG.md` under the new version's heading.
2. Bump `astromesh` in `pyproject.toml` (**two** places: `project.version` and
   `[tool.commitizen] version`) and `astromesh/__init__.py`.
3. Re-lock all three `uv.lock` files — root, `astromesh-cli/`, `astromesh-node/`.
4. Push `main`, then the tag `vX.Y.Z`.

The tag fires two independent publications, Docker Hub and PyPI, and one can fail while the
other succeeds. Check both: `v0.50.0` published its image and failed on PyPI.

## 5. Keeping this document current

When a package version changes:

1. Update its version in the package's own `pyproject.toml` / `package.json` / `Cargo.toml` and its `__init__.py`.
2. Update `docs-site/src/data/ecosystem.ts` (the source of truth for the site map and release ledger).
3. Update this file (`docs/ECOSYSTEM_DEPENDENCIES.md`).
4. Update `docs-site/src/content/docs/getting-started/ecosystem.md` if the prose description of the component changed.

When a new dependency is added between monorepo packages, update **Section 2** of this file and the corresponding prose in the docs-site ecosystem page.
