# Bio RA RAG

[![tests](https://github.com/KIM-YUNHO/Bio_RA_RAG/actions/workflows/tests.yml/badge.svg)](https://github.com/KIM-YUNHO/Bio_RA_RAG/actions/workflows/tests.yml)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)

[한국어](README.md) | **English**

**Evidence-cited question answering over public regulatory documents for biosimilar development.**

> 🇰🇷 Design notes, experiment logs and operating guides are written in Korean. See [Documentation (Korean)](#documentation-korean).

<!-- TODO: screenshot of the main RA Q&A screen (answer · citations · highlighted source page) -->

Regulatory-affairs (RA) teams at biosimilar developers spend a lot of time reading precedent. How did EMA, FDA and Health Canada review the products that came before theirs? Which studies, doses and PK margins did those products use? What did the agencies ask, and how long did each approval take? The answers sit across hundreds of pages of assessment reports, review packages and product labels, and many of them are in tables.

Bio RA RAG turns that material into a research tool. A user asks a question in Korean, for example:

> *"Compare the healthy-volunteer PK studies SB17-1001 and ABP 654 20190230 in the EMA reviews: dose, route, comparator, design and follow-up. Distinguish actual BMI distributions from inclusion criteria."*

The answer comes back with **each claim tied to a cited span (a sentence or a table cell) on a specific page of an official document**. The cited page is shown next to the answer with the evidence region highlighted. If the evidence cannot support a claim, that claim is dropped instead of guessed.

The first domain is **ustekinumab** (reference product Stelara) and five biosimilars: SB17 (Pyzchiva), ABP 654 (Wezenla / Wezlana), CT-P43 (Steqeyma), Bmab 1200 (Yesintek) and BAT2206 (Usymro / Starjemza).

## Highlights

- **Corpus:** 111 regulatory documents from EMA, FDA, Health Canada and ClinicalTrials.gov, split into 15,682 chunks with 1,024-dimension vectors, plus 21 agency guidelines.
- **Citations the model cannot fake.** The LLM picks citation IDs only. Code restores the exact quote, document version and page, then checks the numbers, units, table cells and study boundaries.
- **Retrieval tuned on a 100-question golden set.** Recall@8 went from 0.664 to 0.817 after adding cross-encoder reranking.
- **End-to-end answer quality** on a 29-question rubric (two runs each) rose from 278 to 317 out of 384 points.
- **Agentic ingestion with a human in the loop.** A user can ask for a new product to be added in plain language. The LLM only parses the request; code checks names, licence status and the collection plan, and nothing is registered without approval.
- **Everything is versioned.** Each index release has its own manifest and SHA-256 hashes, and the served release is a pointer in PostgreSQL + pgvector.

## Architecture

```mermaid
flowchart LR
  subgraph offline_build["Offline: build a versioned index"]
    A["Ingestion agent<br/>request → plan → staging → approval"] --> B["Collection<br/>EMA · FDA · Health Canada · CT.gov"]
    B --> C["Preprocessing (pipeline H)<br/>native text · Docling · TableFormer<br/>selective PaddleOCR-VL"]
    C --> D["Structure-aware chunking<br/>BGE-M3 embeddings"]
    D --> E[("PostgreSQL + pgvector<br/>versioned releases")]
  end
  subgraph online_answer["Online: answer a question"]
    Q["Question (Korean)"] --> P["LLM planner<br/>facts × products × agencies"]
    P --> R["Hybrid retrieval per group<br/>dense + BM25 → RRF"]
    R --> RR["BGE reranker"]
    RR --> K["Evidence packing<br/>linked tables · study context"]
    K --> G["LLM generation<br/>claims + citation span IDs"]
    G --> V["Verification<br/>numbers · units · tables · boundaries<br/>LLM review"]
    V --> UI["3-pane web UI<br/>scope · answer · source page"]
  end
  E --> R
```

## How it works

### 1. Collection and the ingestion agent

- `collection/` collects public documents from EMA, FDA, Health Canada and ClinicalTrials.gov. It saves original files with SHA-256 hashes, parses page text and builds a catalog (228 documents, mirrored into PostgreSQL).
- `ingestion/` is a conversational agent for adding new products. `gpt-4o-mini` only turns the request into a Pydantic contract. Code then handles the rest:
  - **Name resolution:** against a dictionary built from official product lists.
  - **Licence status:** checked per jurisdiction.
  - **Collection plan and staging:** the agent plans the collection and stages the files.
  - **Approval:** a person approves a check table, and the approval is bound to that table's hash. Registration re-validates the target contract before copying anything.
  - **Edge cases:** the agent declines them with a reason, for example a biosimilar requested before its reference product, or an ingredient with two reference products.
- Sessions, turns, model calls, approvals and events are stored in PostgreSQL.

### 2. Preprocessing: pipeline H

Regulatory PDFs mix clean text layers, broken font encodings, scanned pages and dense statistical tables. Pipeline H (`pipelines/pipeline_h/`, `preprocess/`) works as follows:

- **Text:** uses the PDF's native text layer first. It repairs broken glyph encodings and falls back to OCR (RapidOCR / PP-OCRv6) only where needed.
- **Layout and tables:** Docling Heron for layout, TableFormer for table structure.
- **Selective VLM use:**
  - PP-DocLayoutV3 and border detection find tables that are missing or incomplete. Only those crops go to PaddleOCR-VL.
  - A VLM result replaces the original only if it keeps at least 90% of the structure, numbers and labels. Otherwise the original table stays.
- **Figures:** kept with captions and printed text only. The pipeline does not generate figure descriptions or curve values, so the index never contains numbers that are not printed in the source.
- **HTML documents:** Health Canada decision documents go through their own DOM path.

Pipeline H was chosen after comparing nine configurations (A to H) on a fixed 15-page sample. It reached 88/90 fixed table cells, 32/34 numeric phrases, 18/18 tables and 4/4 figures. The best non-VLM baseline reached 73/90 cells.

### 3. Indexing

- **Chunking:**
  - Chunks follow sections, studies and analyses.
  - Body text targets 768 tokens (maximum 1,024), with a 96-token overlap inside a section.
  - Tables and figures can use up to 2,048 tokens.
  - Table headers, closed row blocks and footnotes stay with their rows.
- **Embeddings:** `BAAI/bge-m3` dense embeddings (1,024 dimensions, L2-normalised), computed locally. A vector is reused only when the exact input text and the model revision match.
- **Releases:** each index is published as a release with a manifest and hashes, then loaded into pgvector with `storage.publish_release`. The service reads the active release from the database.

### 4. Retrieval

- **Planning:** an LLM planner breaks the question into the facts it needs. Each fact gets one English search query that keeps qualifiers such as the indication and study ID. The planner also sets the product and agency scope.
- **Grouped search:** retrieval runs separately for each *task × product × agency* group, so a "5 products × 3 agencies" comparison is not taken over by one product's documents.
- **Ranking:** each group fuses dense top-40 and BM25 top-40 (SQLite FTS5) results with reciprocal rank fusion. `BAAI/bge-reranker-v2-m3` re-scores the candidates, and its ranking is fused back in with RRF. The top 8 results per group go to generation.

### 5. Generation and verification

- **Evidence packing:**
  - Restores section and study titles from the source.
  - Attaches tables and figures that the text references, and adds surrounding text from the same study.
  - Drops tables whose printed study ID conflicts with the inherited title.
  - Never cuts a source passage in the middle. If the 65,536-token budget is exceeded, whole evidence packets are dropped and logged.
- **Citations:** the model returns claims with citation span IDs. Code rebuilds each quote from the source, so quotes cannot be stitched together or invented.
- **Code checks:**
  - Numbers, dates and units must appear in the cited span.
  - Table values must match their header, arm, unit and statistic.
  - Dose, route, time point and comparator conditions are checked.
  - Document, product, study and study-part boundaries are respected.
  - Agency conclusions are kept separate from applicant statements.
- **Review:** a second LLM pass checks each claim against its citations.
- **Output:** only verified claims reach the answer. Each question is marked `answered`, `partial` or `not_found`, and the service drafts a review memo and agency-meeting questions. A question uses at most three LLM calls (plan, generate, review).

### 6. Service

The service is FastAPI plus plain JavaScript (`rag_service/`).

- **Left pane:** search scope (ingredient → product → document, agencies, guidelines).
- **Centre pane:** multi-turn chat and a board of development-stage memos (bridging, CMC, nonclinical, phase 1 to 3, and others).
- **Right pane:** the source viewer, with the page image, highlighted evidence, crop and PDF.
- **Also included:** an append-only review log per answer, Markdown export, a window for the ingestion agent, and an OpenAPI page.

A workspace demo applies the same evidence rules to internal documents. It uses synthetic data with fictional partner names. Given a reference date, it rebuilds the status of requests, agreements and reports, and drafts responses for partner meetings and agency questions:

<p align="center"><img src="docs/demo/internal_pipeline_v4/img/03_ai_draft_T4.png" width="720" alt="Workspace demo: AI draft for an agency-question response, with judgement, evidence, gaps and next actions, each linked to source units"></p>

## Evaluation

All numbers come from fixed evaluation sets that the team built during development. Details are in [07_EVALUATION](docs/current/07_EVALUATION.md) and the [serving comparison report](docs/evaluation/CURRENT_SERVING_COMPARISON_2026-10-19.md) (Korean).

**Retrieval golden set.** 100 questions with 235 primary answer bundles. The plan, question, scope and gold labels are fixed, and first- and second-stage retrieval are scored.

| Configuration (same candidate pool) | Recall@8 | nDCG@8 | MRR |
| :-- | --: | --: | --: |
| Hybrid (dense + BM25, RRF), no reranker | 0.664 | 0.501 | 0.466 |
| + BGE reranker, fused by RRF **(served)** | **0.817** | **0.664** | **0.619** |
| + BGE reranker, rerank only | 0.834 | 0.700 | 0.659 |

The candidate pool's Recall@40 is 0.821 for dense, 0.864 for BM25 and 0.889 for hybrid. The rerank-only variant scores higher on average. The served RRF fusion keeps some approval-date and excipient hits in the top 8 that rerank-only loses, so the choice between them is still open.

**End-to-end answers.** 29 questions, two runs each, rubric scored out of 384 points, with `gpt-5.6-luna` as the main LLM.

| Configuration | Score / 384 | Claims dropped by verification | Median / max latency |
| :-- | --: | --: | :-- |
| Before reranking | 278 | 86 | 17.5 s / 52 s |
| + reranker (ask unit) and RRF | 311 | 85 | 18.1 s / 75 s |
| + reranker (fact-query unit) | 305 | 72 | 20.3 s / 99 s |
| + one English query per fact, with qualifiers **(served)** | **317** | 71 | 18.5 s / 78 s |

**Diagnostics.**

- **Loss attribution:** each missed answer item is traced to the stage where it was lost (retrieval, ranking, generation, verification or an upstream step). For the served configuration, generation accounts for 22 lost points, ranking 16, verification 12 and retrieval only 4.
- **Plan stability:** the planner rebuilt the plan four times for each of 39 fact questions. Minimum fact recall rose from 0.824 to 0.941, and the share of answers that appear in some plans but not others fell from 9.8% to 0%.

**How to read these numbers.**

- The 29 questions were used throughout development, so the end-to-end scores may be overfitted to them.
- Part of the golden set uses silver labels, and no domain expert has labelled it independently.
- Citation matching and code checks are not expert verification. The service reports `numeric_accuracy_certified: false`.

## Decisions driven by measurement

- **Reranker query:** the golden set picked the query unit used for reranking. Fact-level queries beat question-level queries (Recall@8 0.843 vs 0.804 on the fixed-plan set).
- **A re-chunking candidate was rejected.** Release 05 re-chunked documents by section titles. It was built and compared in full, then not adopted.
- **Qualifiers stay in planner queries.** Removing them made retrieval more stable on paper, but answer scores dropped from 317 to 302.
- **Dates move to a lookup layer.** Loss attribution showed that most of the remaining error is in approval-date timelines. That led to the [structured fact layer design](docs/project/STRUCTURED_FACT_LAYER_DESIGN_2026-10-25.md) (Korean), which answers registry facts by lookup instead of RAG.

## Tech stack

| Area | Tools |
| :-- | :-- |
| Language and runtime | Python 3.12, uv |
| Document processing | PyMuPDF, pdfplumber, pypdfium2, Docling (Heron, TableFormer), RapidOCR, PP-OCRv6, PP-DocLayoutV3, PaddleOCR-VL |
| Retrieval | BGE-M3 (dense), BM25 (SQLite FTS5), RRF, BGE-reranker-v2-m3, sentence-transformers, PyTorch (CUDA) |
| LLM | OpenAI API (`gpt-5.6-luna` for planning, generation and review; `gpt-4o-mini` for the ingestion agent), optional Ollama |
| Data | PostgreSQL 17 + pgvector 0.8 (Docker), psycopg, Pydantic contracts |
| Service | FastAPI, uvicorn, vanilla JavaScript |
| Quality | about 1,100 `unittest` cases (GitHub Actions), golden-set retrieval evaluation, rubric-based end-to-end evaluation |

## Repository layout

```text
collection/        document collection: catalog, download, parse, verify
ingestion/         ingestion agent, PostgreSQL access and migrations
product_search/    staged collection used by the agent (discover → collect → promote)
pipelines/         pipeline_h: the standard preprocessing pipeline
preprocess/        shared preprocessing library (extraction, source, ocr, tables, visual)
rag/               chunking, embedding, retrieval, generation and verification
  ├─ ra/           RA answer pipeline: plan, retrieve, read, generate, review
  ├─ evidence/     evidence selection and source matching
  ├─ index/        chunking, embeddings, releases
  ├─ retrieval/    hybrid search, reranker, scope
  └─ llm/          model clients
rag_service/       FastAPI service and web UI
storage/           pgvector loading and release publishing
eval/ · gold/      evaluation scripts and gold sets
tests/             unit tests by area
configs/ · data/   collection rules, catalogs, release manifests (built indexes are not in git)
docs/              documentation (Korean)
```

## Getting started

The full system needs local models, a GPU and the built index, so most readers will want option 1.

### 1. Look around (no setup)

Start with the [Evaluation](#evaluation) section, the [workspace demo walkthrough](docs/demo/internal_pipeline_v4/README.md) and the stage-by-stage docs in [`docs/current/`](docs/current/README.md) (Korean).

### 2. Run the service on a prebuilt index

**Requirements:**
- Windows with PowerShell (the helper scripts are PowerShell)
- Python 3.12 and [uv](https://docs.astral.sh/uv/)
- Docker
- An NVIDIA GPU with CUDA 12.6, recommended for the local embedding model and reranker
- An OpenAI API key

The built release and the database dump are not stored in git; the team shares them separately (see [`storage/HANDOFF.md`](storage/HANDOFF.md), Korean).

```powershell
# Creates .env, starts PostgreSQL + pgvector, restores the dump, runs uv sync, unpacks the data bundle, fetches BGE-M3
.\scripts\setup_local.ps1 -Dump <path\to\biosim.dump> -DataZip <path\to\biosim_data.zip>

# Put OPENAI_API_KEY in .env, then start the service at http://127.0.0.1:8897/
.\scripts\start_ra_service.ps1
```

### 3. Full workflow: collect → preprocess → index → serve

This is the workflow a real user follows. It needs a GPU, a separate Docling/Paddle environment (`pipelines/pipeline_h/vendor/compare_study_standalone/setup.ps1`, `download_models.py`) and several hours for a full run. Collection does not yet trigger indexing, so each step is started by hand.

```powershell
# 1. Ask for a product in plain language; approve the staged collection in the agent (or the service's data window)
uv run python -m ingestion.agent

# 2. Preprocess, chunk and embed with pipeline H
#    (copy pipelines/pipeline_h/config.example.json to config.local.json first)
uv run python -X utf8 -m pipelines.pipeline_h.run --run pipelines/pipeline_h/runs/<run_name>

# 3. Publish the release to pgvector and make it the served index, then restart the service
uv run python -m storage.publish_release data/versions/<release_id>/embedded/release --serve
```

To add documents to an existing release, use `prepare_supplement` → `run --supplement` → `merge_release`. See [02_PREPROCESSING](docs/current/02_PREPROCESSING.md) (Korean).

### Tests

The full suite, with the local model stack installed by `uv sync`:

```powershell
uv run python -X utf8 -B -m unittest discover -s tests -t .
uv run python -X utf8 -B -m unittest pipelines.pipeline_h.test_policy pipelines.pipeline_h.test_batch pipelines.pipeline_h.test_html_source
```

CI runs the same tests on Linux without the GPU model stack, local models or data. It installs [`configs/env/requirements-ci.txt`](configs/env/requirements-ci.txt) and skips the six tests listed in [`scripts/run_ci_tests.py`](scripts/run_ci_tests.py) (the local reranker, Ollama models, and guideline source files). The rest (about 1,070 tests) must pass:

```bash
pip install -r configs/env/requirements-ci.txt
python -X utf8 -B scripts/run_ci_tests.py
```

## Limitations and next steps

- **Indexing is manual.** A collected product becomes searchable only after preprocessing, publishing and a service restart. There is no automatic chain yet.
- **Narrow scope.** The index covers one ingredient. The reference product (Stelara) and PMDA documents are collected but not indexed.
- **No independent ground truth.** The evaluation sets were built by the team, and the outputs are research aids, not certified regulatory content.
- **Timeline questions are the weakest area.** The [structured fact layer](docs/project/STRUCTURED_FACT_LAYER_DESIGN_2026-10-25.md) (designed, not built) would answer registry facts such as approval dates, MAH and shelf life by lookup.
- **Windows-first tooling.** Older data manifests still record the original workspace's absolute paths. `rag/index/portable_paths.py` maps them to this checkout at runtime.

## Team and my role

This was a team project, built in October 2026. <!-- TODO: team size and members -->

**My role: Team Lead · End-to-end system design & integration**

- Defined the problem from RA workflow research and scoped the first domain (ustekinumab biosimilars across EMA, FDA and Health Canada).
- Designed the end-to-end workflow, from the ingestion agent through preprocessing, indexing, retrieval and verified generation to the web service, and integrated each stage into one versioned pipeline.
- Built the evaluation loop (golden sets, loss attribution, plan stability) and used it to make design decisions.
- Ran the shared codebase through pull-request review.

## Documentation (Korean)

| Document | Contents |
| :-- | :-- |
| [docs/current/](docs/current/README.md) | Current serving state, stage by stage: collection, preprocessing, index, retrieval, generation, service, evaluation |
| [docs/README.md](docs/README.md) | Index of all documents |
| [Team guide](docs/project/TEAM_GUIDE.md) | Previous README: folder structure, data versions, local setup, change log |
| [RA workflow and PoC review](docs/project/BIOSIMILAR_WORKFLOW_AND_POC_REVIEW_2026-10-04.md) | Problem definition: how biosimilar RA work is done |
| [Preprocessing decision](docs/preprocessing/FINAL_PREPROCESSING_DECISION_2026-10-14.md) | Comparison of configurations A to H and why H was chosen |
| [RAG pipeline guide](docs/rag/RAG_PIPELINE_CHUNK_EMBEDDING_GUIDE_2026-10-14.md) | Chunking, embedding, retrieval and verification in depth (as of 2026-10-14) |
| [Query handling log](docs/RA_QUERY_HANDLING_LOG.md) | Experiment-by-experiment change log of retrieval and generation |
| [Ingestion agent plan](docs/collection/INGESTION_AGENT_DB_PLAN_2026-10-14.md) | Agent design, database schema, implementation record |

## License and data

- The code is released under the [MIT License](LICENSE).
- Source documents are public documents from EMA, FDA, Health Canada and ClinicalTrials.gov, and remain subject to those organisations' terms. Raw PDFs and built indexes are not part of this repository.
- The internal-document demo uses synthetic data and fictional company names.
- This is a research prototype. It does not provide regulatory or medical advice.
