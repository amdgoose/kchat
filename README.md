# KChat — Khassoum Corporation

KChat is a private, multi-user web interface powered by **Hermes Agent**. This repository contains the application source, frontend, account-scoped tools, Hermes administration extension, media adapters, tests, and deployment tools for installation on another server.

## Current deployment — December 2026

The reference deployment uses **Qwen4-35B-A3B BF16 on two MI210 GPUs**.
Ordinary chat and code use native fast reasoning by default; direct document
and delivery turns keep thinking off. Profiling supports this pinned runtime,
and captures remain until their owner deletes them. LTX generation and Retake
weights remain pinned in CPU RAM across jobs and mode changes. PDF, Word,
Excel and PowerPoint requests accept common French/English vocabulary and
clear spelling mistakes, with real exported attachments.

See [the December release and validation](docs/RELEASE-2026-12-13.md).
Model weights, profiles with credentials and generated user content are not included.
The older MI210 GEMV/MoE tuning packages remain archived for their validated
Qwen3.6 runtime; they are not automatically applied to Qwen4.

## Features

- Public, browser-only LLM performance simulator at `/simulator`: 172 model presets across 28 families, 12 GPU/APU profiles, searchable size/family filters, KChat-synchronized French/English/Spanish/German UI, editable architecture/cache parameters, PCIe/xGMI/NVLink/NVSwitch paths and TP scaling, memory validation, roofline/context/batch charts, observed-efficiency comparison and timed text examples. Presets use uncalibrated projections with architecture-coverage warnings. Memory, context, interconnect and basic tensor partitions must be feasible before headline TPS or timings appear; hypothetical sizing math is separate and does not model CPU offload. Analytical predictions stay primary. Users can optionally compare their own measured decode rate; observations never calibrate the prediction or replace the simulated speed. GPU changes and saved scenarios reconcile incompatible named link presets with an explicit editable PCIe fallback; custom links and physical feasibility checks are preserved. See [the simulator method](docs/SIMULATOR.md).

- Continuous LTX + FilmCraft videos up to 140 seconds, original-image guidance for speaking clips, relaxed speech and recoverable previews. Content quality is reviewed by the user. See [the November video update](docs/VIDEO-2026-11.md).

- Rust Windows x86_64 cross-compilation with separate .exe ZIPs, DLL checks, and explicit build-versus-execution validation reports.

- Application projects with preinstalled Rust/Cargo, C/C++, Python and Node.js tooling; compile/test/export workflows and preserved executable permissions.

- Dedicated document generation with PDF rendering checks and Word/Excel support.
- Account-private Hermes runtime, official bundled and optional skills, native tool compatibility, and compact tool discovery.
- Browser DNS and outbound HTTP proxy support inside isolated containers; verified website image download and inline delivery.
- Sign-up with an email verification link valid for 10 minutes; profile and password management; account recovery by email or a verified WhatsApp number.
- Streaming chat, attachments and drag-and-drop uploads, private conversation history, Markdown tables, usage statistics, and context utilization.
- Five themes, customizable accent colors, and French, English, Spanish, and German interfaces.
- A 500 MB document library per account, folder trees, local Tesseract OCR, and SQLite FTS5 retrieval over selected documents.
- Account-scoped memory and history; Chromium browsing and code execution in isolated containers.
- Image and video adapters for local GPU services; email, WhatsApp, and static website publishing for each account.
- Hermes sub-agents, scheduled autonomous tasks, and reminders managed through natural-language requests.
- A **KChat Accounts** section in Hermes (labeled **Comptes KChat**) for administrators to list accounts, delete their data, and initiate password resets.

Each account has separate sessions, data, memories, and schedules. The administrator selects the model. Credentials from the administrator's personal profile are not shared with KChat accounts.

## Installing on another server

Read **[INSTALLATION.md](docs/INSTALLATION.md)**, then copy `deploy/deployment.example.toml` to `deployment.toml` and adjust the paths and domains. The preparation script generates a separate directory containing the configured application, service units, and Nginx configuration. It does not modify existing services. The detailed installation, dependency, and migration guides are currently in French.

```bash
python3 deploy/prepare.py --config deployment.toml --output build/new-server
```

**Hermes is an external dependency**, as are the AI model, GPU inference services, and WhatsApp bridge. Their model weights and authenticated account state are not included. Versions and integration requirements are documented in [DEPENDENCIES.md](docs/DEPENDENCIES.md).

To transfer users and their documents, follow [MIGRATION.md](docs/MIGRATION.md). A fresh installation starts without accounts or conversations.

## Repository layout

| File or directory | Purpose |
| --- | --- |
| `app.py`, `features.py` | Authentication, chat, private storage, and retrieval-augmented generation (RAG) |
| `static/` | Complete frontend and bundled Markdown renderer |
| `account_tools.py`, `personal_tools.py`, `agent_jobs.py` | Identity, memory, reminders, message delivery, and autonomous work |
| `sandbox/`, `sandbox_service.py` | Browsers and scripts isolated by account or execution |
| `document_agent.py`, `document_renderer.py`, `office_renderer.py` | Document planning, rendering, and validation |
| `native_capabilities.py`, `native_catalog.py`, `runtime_state.py` | Private Hermes tools, skills discovery, and persisted account runtime |
| `web_image_lookup.py` | Source-restricted image retrieval and subject verification |
| `plugins/kchat_account/` | Tools exposed to the KChat Hermes profile |
| `hermes_admin/` | Account management extension for Hermes |
| `integrations/` | Image reference and video adapters |
| `deploy/` | Configuration, preparation, and activation on a new server |
| `patches/`, `snapshot.json` | Hermes compatibility patch and deployed source/runtime revision |
| `legacy/` | Original server installers, retained for reference; do not run these for a new installation |
| `tests/` | Backend (`test_*.py`) and frontend (`test_*.cjs`) regression tests |
| `qa/simulator-baselines/` | Earlier simulator modules used only as test baselines |

## Testing

From a Linux environment with Hermes and the required dependencies installed:

```bash
PYTHONPATH=.:tests:/path/to/hermes-agent python -m unittest discover -s tests -t tests -p 'test_*.py'
python -m unittest discover -s deploy -p 'test_*.py'
node tests/test_frontend.cjs
node tests/test_markdown.cjs
node --test tests/test_simulator*.cjs
ruff format --check . && ruff check .
```

GitHub Actions (`.github/workflows/ci.yml`) runs on every pull request: a blocking-errors Ruff lint, the deployment tests, the backend test modules that do not import Hermes, and the Node frontend, Markdown and simulator tests. The Hermes-dependent modules still have to be run on a server with Hermes installed.

Backend tests use a temporary database and mocked delivery transports. Live checks on the reference server also covered two independent accounts, two sub-agents, file handling, a scheduled task executed after a service restart, recurring tasks, and cancellation.

## Data and licensing

No passwords, API tokens, `.env` files, user accounts, conversation histories, user documents, or generated media are included. Connection credentials are configured separately on the server. Example domains and identifiers are not secrets.

KChat's source is maintained in this private repository for Khassoum Corporation; no additional public distribution license is granted here. Third-party components retain their own licenses, including Markdown-it (`static/vendor/markdown-it.LICENSE`) and Hermes in its upstream repository.

Windows application requests use a dedicated Qwen generation, compilation, repair and functional replay pipeline. Sources and a native `.exe` are exported together only after checks pass. See [the Windows pipeline](docs/DEPENDENCIES.md#parcours-générique-de-création-dapplications-windows) for its scope and validation limits.

## Projets, suivi et partage — novembre 2026

La file FIFO affiche l’attente et mesure le premier texte visible. Les réponses acceptent un retour utilisateur et un partage révocable avec sélection explicite des fichiers. Les projets réunissent conversations, consignes, documents et livrables. Mon espace présente mémoire, rappels et tâches. La bibliothèque combine recherche lexicale et sémantique locale, avec une lecture complète du texte extrait.

Voir [le guide utilisateur et d’exploitation](docs/PRODUCT-2026-11.md) pour les contrôles d’accès, la migration, les limites de lecture, la configuration privée du service d’embeddings et les tests de recette.
