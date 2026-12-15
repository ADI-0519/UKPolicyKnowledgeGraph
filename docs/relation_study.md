# Passage-grounded relation study

## Scope and evidence

The study verifies candidate relations between known KG nodes. It does not
measure event discovery, entity linking or exhaustive extraction recall.
Event/entity selection uses the existing graph, built using heuristic and LLM
extraction: this is a selection bias, not independent end-to-end evaluation.

[Version 1](../data/evaluation/relations/v1.json) freezes 135 candidates from 15
documents: five documents and 45 candidates per split. **Verified human relation
labels and measured human-benchmark results are pending.** Existing extraction
gold and event-level RAG labels lack recorded reviewer provenance and are not
imported as relation judgments.

## Sampling and splits

- Development: non-Guardian documents published on or before 8 April 2026.
- Source holdout: Guardian documents published on or before that date.
- Temporal holdout: non-Guardian documents published strictly after that date.
  Later Guardian documents are excluded to separate the two shifts.

All sources come from the March–April snapshots. This chronological test is
**within that window**, not generalisation to an independently collected later
monthly period. No model training is performed on development data.

The sampled development documents are all GOV.UK; the temporal sample contains
four GOV.UK and one Parliament document. Its aggregate therefore also changes
source composition. Use the per-source result breakdown to inspect this
confound; do not describe the aggregate as a time-only controlled comparison.

Repeated canonical URLs and exact normalized body/summary text are excluded
before sampling; eight excluded records are listed in the manifest. Known event
IDs cannot cross splits. Differently worded stories can still describe the same
real event; near-duplicate/event-coreference review remains a limitation.
Sampling is deterministic by hashed document ID with one graph event per
document. Each predicate receives two existing/mentioned/deterministic
alternatives and one wrong-type control. These are candidates, not gold labels.
Wrong-type controls are artificial, so this pool does not estimate natural-source
precision.

To prepare a separate version from available snapshots:

```bash
python -m src.relation_study prepare --output .local/new-study --per-split 5
```

Preparation refuses to overwrite benchmarks or annotation sheets. Truly later
reporting periods require new archived sources and their graph, an appropriate
cutoff and a new benchmark version; do not relabel this snapshot as that evidence.

## Human annotation

```bash
python -m src.relation_study annotate
```

This creates `.local/study/annotations.csv`. Rows are shuffled deterministically,
omit model outputs/confidence/split assignments, and include the event, relation,
object, source URL/date and all source passages. Judge the source, not whether
the graph already contains the edge:

- `supported`: the actor/institution participates in that specific event, or the
  topic is its subject.
- `unsupported`: the relation is contradicted, misattributed, concerns another
  event, or the target does not play the named relation's role.
- `uncertain`: available text does not settle the relation. Incidental mentions,
  publisher identity and outside knowledge do not establish participation.
  Absence of a name alone does not prove a relation false.

Fill `label`, `evidence_passage_id`, `evidence_quote`, `rationale`, `annotator` and
`annotated_at` (ISO date) for every row. Use a real reviewer ID and a verbatim
nonempty quotation, including for unsupported/uncertain judgments; explain
absence/ambiguity in the rationale. Do not copy model verdicts. The importer
validates completeness and citation integrity but cannot prove a human reviewed
the rows.

The format supports a single reviewer; it does not establish independent double
annotation, adjudication or inter-annotator agreement. Complete a second
independent review before making those claims. Local identities and unfinished
labels remain ignored; publish only a consented, documented completed release.

## Predictions and validation

```bash
python -m src.relation_study predict --live
```

Each call receives one candidate and up to three lexically ranked passages from
its own document. Contiguous 800-character passages retain offsets into
`title + newline + normalized body/summary`, plus document hashes. This is
lexical retrieval, not dense retrieval or an NLI model. The model records a
proposal, self-rated confidence and source-support verdict. The evidence gate
requires a supported verdict and an exact nonempty quotation from a retrieved
passage. This fallible self-assessment is **not independent proof of entailment**.
Negation and incidental co-occurrence remain possible failure modes.

The ontology gate reads object-property, domain and range declarations, follows
subclass ancestry, rejects known disjoint types and respects irreflexivity. It
is a closed-world application validator, not complete OWL reasoning. Anonymous
class expressions are unsupported and fail closed. Nodes are not created or
retyped to make proposals pass.

The requested model defaults to `gpt-4o-mini`. Cache keys bind candidate, full
retrieved text, prompt/schema hash and requested model; responses have timestamps.
The legacy client does not capture the provider's exact backend model revision.
New live runs can differ; replay and ablations reuse frozen response bytes.
Confidence is not calibrated. Missing/malformed responses and authentication
failures are errors, not heuristic substitutes. Without `--live`, every decision
must already be cached.

## Comparisons and denominators

```bash
python -m src.relation_study evaluate
```

Evaluation checks pool, passages, graph and prediction-context hashes and refuses
incomplete labels/predictions. A label-token co-occurrence heuristic is compared
with unfiltered, evidence-only, ontology-only and combined-filter LLM decisions.
All LLM ablations reuse identical predictions: this isolates filtering, **not
retrieval's effect on reasoning**. No model call occurs during evaluation.

Thresholds 0, 0.5, 0.75, 0.9 and 1 are frozen before review. Do not choose a
deployment threshold by maximising holdout scores. Materialisation defaults to
0.5. Let TP/FP count accepted supported/unsupported labels, U accepted uncertain
labels, A all accepted relations and N all candidates:

| Field | Definition |
| --- | --- |
| `precision_adjudicated` | TP / (TP + FP), using decisive labels only; does not imply multiple-reviewer adjudication |
| `precision_lower_bound` | TP / A, treating uncertain acceptances as incorrect |
| `precision_upper_bound` | (TP + U) / A, treating uncertain acceptances as correct |
| `recall_supported_candidates` | TP / all candidates labelled supported |
| `acceptance_coverage` | A / N, not extraction recall |

Undefined ratios are JSON `null`; uncertainty counts are included. Report all
split counts and curves together. Fifteen documents is a small pilot with
clustered relations, not evidence of statistical significance. Reports record
hashes of graph, benchmark, annotations, predictions and prompt plus the protocol.
Each result also includes per-source and schema-valid/schema-invalid strata.
Inspect the schema-valid stratum separately so deliberately wrong-type controls
do not dominate apparent improvements from the ontology filter.

## Graph output and software checks

```bash
python -m src.relation_study apply
python -m pytest -q
ruff check .
ruff format --check .
```

Application writes `.local/study/apply.json` and a sibling Turtle graph, recording
per-candidate accepted/rejected decisions and reasons. `added_triples` counts new
edges, not accepted candidates already in the graph. The input graph is retained,
**not retrospectively validated**; do not call the whole output evidence-verified.
The audit output must end in `.json`; its graph uses the sibling `.ttl` path.
Outputs cannot overwrite the benchmark, predictions, human labels or input graph.

End-to-end tests use explicitly synthetic judgments and mocked responses.
Passing tests establish software behavior, not empirical model quality or human
annotation. Legacy reports retain historic scope; 91/94 event correctness is not
127-relation precision.
