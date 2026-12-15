# UK Policy Knowledge Graph

A UK policy knowledge graph linking events, actors, institutions and topics.
The original coursework pipeline is preserved below. The relation study adds
source-passage retrieval, ontology checks, blinded annotation and paired filter
ablations without treating old event-level judgments as relation labels.

## Relation study: current status

| Capability | Evidence / status |
| --- | --- |
| Passage retrieval and relation checks | [Implementation](src/relation_grounding.py), including exact citations and domain/range checks |
| Frozen development, source and chronological splits | [Version 1 benchmark](data/evaluation/relations/v1.json): 135 candidates, 15 documents; 8 duplicates excluded |
| Heuristic and cached LLM comparisons | [Evaluator](src/evaluate_relations.py), with evidence-only, ontology-only, combined and unfiltered decisions |
| Human relation judgments | **Pending.** Annotation exports have blank labels; legacy reviewer provenance is unverified |
| Measured precision–coverage results | **Pending.** No new human-benchmark scores are claimed |

The chronological holdout uses later publication dates **within March–April
2026**, not a new later collection. The evidence gate combines a fallible model
support verdict with citation-integrity checks; it does not prove entailment.

### Run the relation study

Python 3.11 is used by CI. Create and activate a virtual environment and install
`requirements.txt`, then:

```bash
# Export a blinded annotation sheet for the committed frozen candidate pool.
python -m src.relation_study annotate

# Cache-only by default; missing predictions cause an error.
python -m src.relation_study predict

# Explicitly allow sending retrieved passages to OpenAI and paid API calls.
# Requires a valid OPENAI_API_KEY in the ignored .env file.
python -m src.relation_study predict --live

# Only succeeds after every relation has a genuine human judgment.
python -m src.relation_study evaluate

# Write combined-filter decisions, an audit and a separate Turtle graph.
python -m src.relation_study apply
```

See [the study guide](docs/relation_study.md) for annotation rules, denominators,
sampling limitations and reproducibility. Local annotations, caches and working
specifications are ignored. Tests use synthetic labels, not human data.

## Legacy coursework pipeline

Knowledge Engineering coursework: a knowledge graph of UK parliamentary and government policy events reported in UK news, built over a rolling 30-day collection window from structured and unstructured sources. The submitted snapshot covers 23 March 2026 to 22 April 2026 and is fixed for examiner reproducibility.

## Reproducing the Submitted Run (examiners start here)

The pipeline is designed to be reproduced **offline from cached snapshots**. No API keys are required. Run:

```bash
python -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -r requirements.txt
python -m spacy download en_core_web_sm

python -m src.main --from-cache
```

### Required cached artefacts

`--from-cache` reads from two directories that must be present at the repo root:

- `data/raw/{guardian,parliament,govuk,wikidata}/` — source API snapshots used as the input to normalisation and extraction.
- `data/cache/openai/` — cached OpenAI responses for the LLM-assisted extraction (Stage 3) and the RAG completion step (Stage 9). With this cache present, the pipeline runs fully offline and produces the same triples as the submitted run. Without it, Stage 3 will fall back to heuristics only and Stage 9 will skip RAG enrichment, so the completed graph will differ.

If either directory is shipped as a separate archive, unpack it at the repo root before running the command above.

### What to look for after the run

Generated artefacts land in `output/` (non-timestamped, always reflecting the most recent run) and `data/processed/` (timestamped JSON stage outputs):

- `output/completed_kg.ttl` — the final knowledge graph.
- `output/query_results.json` — row counts and bindings for all 20 competency queries (expected: `20/20` queries return at least one row).
- `output/validation_results.json` — SPARQL-based graph validation report (expected: `0` errors; 1 warning-severity rule, V15, may report violations for GOV.UK records where no department could be identified).
- `output/completion_audit.json` — per-event summary of links added during Stage 9 completion.
- `output/kg_summary.json` — headline metrics (triple counts, coverage, completion deltas).

## Data Sources

- **Guardian API** — UK politics and policy reporting, full article text.
- **UK Parliament / Hansard written statements API** — official parliamentary source records.
- **GOV.UK Search API** — government policy, guidance, announcements, speeches, consultations, press releases.
- **Wikidata** — optional enrichment for UK politicians, parties, and government bodies via SPARQL.

## Repository Structure

- `src/` — ingestion, extraction, RDF mapping, completion, SPARQL execution, validation.
- `ontology/news_ontology.ttl` — event-centred TBox (generated by `src/build_ontology.py`).
- `queries/news_competency_queries.rq` — 20 SPARQL competency queries.
- `kg/` — generated Turtle outputs (prototype and completed KG).
- `docs/` — competency questions, mapping specification, completion analysis, evaluation methodology and results.
- `tests/` — automated pytest suite covering ontology, extraction, RDF, completion, queries, and validation.
- `data/` — cached raw API snapshots (`raw/`) and cached LLM responses (`cache/`). Required for `--from-cache`.

## Pipeline Stages

`src/main.py` runs 12 stages end to end:

1. **Collect** — fetch Guardian articles, Parliament written statements, GOV.UK records, and optional Wikidata enrichment (or load cached snapshots under `--from-cache`).
2. **Normalise sources** — convert source payloads into a shared record format.
3. **Extract** — extract KG-ready policy-event records from article text, combining controlled-list and regex heuristics, spaCy NER, and schema-validated OpenAI extraction.
4. **Normalise extracted records** — validate and clean extracted event, actor, institution, topic, location, article, and source-record fields.
5. **Build ontology** — programmatically construct the event-centred TBox in `ontology/news_ontology.ttl`.
6. **Map source records to RDF** — convert KG-ready records into article, policy-event, institution, topic, location, and source-record triples.
7. **Map Wikidata to RDF** — directly map structured Wikidata entities to RDF.
8. **Merge** — combine ontology, source-derived instances, and Wikidata into `kg/generated/prototype_kg.ttl`.
9. **Enrich / complete** — three sub-steps: (a) add `news:reportsOn` inverse links, (b) add `news:matchedToSourceRecord` cross-source matches, (c) RAG step that proposes missing `news:involvesActor` / `news:involvesGovernmentBody` / `news:concernsPolicyTopic` links, grounded in retrieved KG context and validated against a closed vocabulary and institutional blocklist. Writes `kg/generated/completed_kg.ttl`.
10. **Query** — run the 20 SPARQL competency queries against the completed KG and save results.
11. **Validate** — run SPARQL-based graph validation rules and save a violations report.
12. **Summarise** — write a completion audit and a KG summary (triple counts, coverage, completion deltas) to `output/`.

## Running Tests

```bash
python -m pytest
```

## Running Evaluations

After reproducing the submitted run with `python -m src.main --from-cache`, the evaluation scripts can be run with their default artefacts:

```bash
python -m src.evaluate_extraction evaluate
python -m src.evaluate_rag
python -m src.evaluate_completion
```

These commands align with the evaluator defaults in `src/`:

- `src.evaluate_extraction evaluate` scores the latest `data/processed/*_kg_records.json` predictions against `data/evaluation/gold_standard_extraction.json`, writing `output/extraction_evaluation.json` and `docs/extraction_evaluation.md`.
- `src.evaluate_rag` reads `output/completion_audit.json` and cached RAG completion payloads, writing `output/rag_evaluation.json` and `docs/rag_evaluation.md`.
- `src.evaluate_completion` compares `kg/generated/prototype_kg.ttl` with `kg/generated/completed_kg.ttl` for the selected competency questions, includes cached direct-LLM baseline answers when available, and writes `docs/baseline_comparison.md`.

## Live-API Mode (not required for marking)

To re-collect data from live APIs instead of using the shipped cache:

```bash
cp .env.example .env    # then fill in GUARDIAN_API_KEY and OPENAI_API_KEY
python -m src.main
```

Parliament, GOV.UK, and Wikidata do not require API keys.

Useful flags:

- `--skip-wikidata` — skip the Wikidata enrichment stage.
- `--wikidata-snapshot PATH` — use a specific cached Wikidata snapshot.
- `--no-save-snapshots` — do not write fresh raw snapshots during live collection.
