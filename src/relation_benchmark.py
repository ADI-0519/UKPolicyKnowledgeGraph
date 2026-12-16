"""Freeze relation candidates, disjoint splits, and blinded human judgments."""

import csv
import json
from collections import Counter
from datetime import date
from pathlib import Path

from rdflib import RDF, RDFS, Graph, URIRef

from src.build_ontology import NEWS, SCHEMA
from src.relation_grounding import (
    RELATIONS,
    Candidate,
    Passage,
    fingerprint,
    graph_fingerprint,
    serialise,
    split_passages,
    type_closure,
)

SPLITS = ("development", "source_holdout", "temporal_holdout")
ANNOTATION_LABELS = frozenset({"supported", "unsupported", "uncertain"})
ANNOTATION_FIELDS = (
    "candidate_id",
    "subject",
    "relation",
    "object",
    "source_url",
    "published_at",
    "passages",
    "label",
    "evidence_passage_id",
    "evidence_quote",
    "rationale",
    "annotator",
    "annotated_at",
)


def read_json(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def write_json(path: Path, value) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(value, indent=2, ensure_ascii=False, allow_nan=False) + "\n", encoding="utf-8"
    )


def assign_splits(records: list[dict], *, held_out_source: str, cutoff: str) -> dict[str, str]:
    boundary = date.fromisoformat(cutoff)
    assignments = {}
    groups = {}
    seen_ids = set()
    for record in records:
        if record["id"] in seen_ids:
            raise ValueError("Duplicate document ID")
        seen_ids.add(record["id"])
        published = date.fromisoformat(record["published_at"][:10])
        # Later held-out-source documents are excluded to separate the two shifts.
        if record["source_system"] == held_out_source:
            if published > boundary:
                continue
            split = "source_holdout"
        else:
            split = "temporal_holdout" if published > boundary else "development"
        text = record.get("content") or record.get("summary") or record["title"]
        group_keys = [record["url"].rstrip("/"), fingerprint(" ".join(text.casefold().split()))]
        for key in group_keys:
            if key in groups and groups[key] != split:
                raise ValueError("Duplicate URL or document text crosses evaluation splits")
            groups[key] = split
        assignments[record["id"]] = split
    if set(assignments.values()) != set(SPLITS):
        raise ValueError("Each requested split needs at least one source document")
    return assignments


def prepare_benchmark(
    graph: Graph,
    records: list[dict],
    *,
    held_out_source: str,
    cutoff: str,
    per_split: int = 5,
    alternatives: int = 2,
) -> dict:
    """Sample existing event endpoints, label matches and deterministic distractors.

    Candidates are not gold labels. Graph-assisted entity/event selection limits
    this study to relation verification, not end-to-end extraction recall.
    """
    if per_split < 1 or alternatives < 1:
        raise ValueError("Sampling counts must be positive")
    # Repeated summaries are common in official search results. Exclude every
    # member of a duplicate group, rather than arbitrarily choosing its split.
    keys = {
        r["id"]: (
            r["url"].rstrip("/"),
            fingerprint(
                " ".join((r.get("content") or r.get("summary") or r["title"]).casefold().split())
            ),
        )
        for r in records
    }
    key_counts = Counter(key for pair in keys.values() for key in pair)
    excluded = [r["id"] for r in records if any(key_counts[key] > 1 for key in keys[r["id"]])]
    excluded_ids = set(excluded)
    records = [r for r in records if r["id"] not in excluded_ids]
    assignments = assign_splits(records, held_out_source=held_out_source, cutoff=cutoff)
    by_url = {}
    for article, url in graph.subject_objects(NEWS.articleURL):
        by_url.setdefault(str(url), set()).update(graph.subjects(NEWS.reportedByArticle, article))
    entities = sorted(
        {
            node
            for node, _, _ in graph.triples((None, RDF.type, None))
            if isinstance(node, URIRef) and graph.value(node, SCHEMA.name)
        }
    )
    labels = {node: str(graph.value(node, SCHEMA.name)) for node in entities}
    entity_types = {node: type_closure(graph, node) for node in entities}
    pools = {
        predicate: [
            node
            for node in entities
            if all(cls in entity_types[node] for cls in graph.objects(predicate, RDFS.range))
        ]
        for predicate in RELATIONS
    }
    selected, candidates, passages = [], [], []
    counts = Counter()
    used_events = set()
    for record in sorted(records, key=lambda r: fingerprint(r["id"])):
        split = assignments.get(record["id"])
        events = sorted(set(by_url.get(record["url"], [])) - used_events)
        if split is None or counts[split] >= per_split or not events:
            continue
        event = events[0]
        event_label = str(graph.value(event, SCHEMA.name) or "")
        if not event_label:
            continue
        document_passages = split_passages(record)
        text = " ".join(p.text for p in document_passages).casefold()
        for predicate in RELATIONS:
            pool = pools[predicate]
            existing = set(graph.objects(event, predicate))
            ordered = sorted(
                pool,
                key=lambda node: (
                    node not in existing,
                    labels[node].casefold() not in text,
                    fingerprint([record["id"], str(predicate), str(node)]),
                ),
            )
            targets = ordered[:alternatives]
            # A wrong-type control permits ontology ablations to expose type errors.
            wrong_types = [node for node in entities if node not in pool and node != event]
            if wrong_types:
                targets.append(
                    min(wrong_types, key=lambda node: fingerprint([record["id"], str(node)]))
                )
            for target in targets:
                candidates.append(
                    Candidate.create(
                        record["id"],
                        event,
                        predicate,
                        target,
                        event_label,
                        labels[target],
                    )
                )
        selected.append(
            {
                "id": record["id"],
                "url": record["url"],
                "source": record["source_system"],
                "published_at": record["published_at"],
                "split": split,
                "document_hash": document_passages[0].document_hash,
            }
        )
        passages.extend(document_passages)
        used_events.add(event)
        counts[split] += 1
    if any(counts[split] < per_split for split in SPLITS):
        raise ValueError(
            f"Insufficient graph-linked documents for requested sample: {dict(counts)}"
        )
    body = {
        "schema_version": 1,
        "graph_hash": graph_fingerprint(graph),
        "protocol": {
            "held_out_source": held_out_source,
            "cutoff": cutoff,
            "per_split": per_split,
            "alternatives": alternatives,
            "passage_width": 800,
            "retrieval_limit": 3,
            "thresholds": [0.0, 0.5, 0.75, 0.9, 1.0],
            "scope": "Fixed graph-assisted candidate verification; not extraction recall",
        },
        "excluded_duplicate_documents": sorted(excluded),
        "documents": selected,
        "candidates": serialise(candidates),
        "passages": serialise(passages),
    }
    return {**body, "benchmark_hash": fingerprint(body)}


def validate_benchmark(bundle: dict) -> tuple[list[Candidate], list[Passage]]:
    body = {key: value for key, value in bundle.items() if key != "benchmark_hash"}
    if fingerprint(body) != bundle.get("benchmark_hash"):
        raise ValueError("Benchmark hash mismatch: the frozen pool has changed")
    if bundle["schema_version"] != 1:
        raise ValueError("Unsupported benchmark version")
    candidates = [Candidate(**row) for row in bundle["candidates"]]
    passages = [Passage(**row) for row in bundle["passages"]]
    documents = {row["id"]: row for row in bundle["documents"]}
    if len(documents) != len(bundle["documents"]) or not candidates:
        raise ValueError("Duplicate documents or empty candidate pool")
    if len({c.candidate_id for c in candidates}) != len(candidates):
        raise ValueError("Duplicate candidate IDs")
    event_splits = {}
    for candidate in candidates:
        split = documents.get(candidate.document_id, {}).get("split")
        if candidate.subject in event_splits and event_splits[candidate.subject] != split:
            raise ValueError("Same event crosses evaluation splits")
        event_splits[candidate.subject] = split
    if len({p.passage_id for p in passages}) != len(passages):
        raise ValueError("Duplicate passage IDs")
    if {row["split"] for row in documents.values()} != set(SPLITS):
        raise ValueError("Invalid benchmark splits")
    # Recheck the split protocol even if someone has recomputed the content hash.
    records = [
        {
            "id": d["id"],
            "url": d["url"],
            "source_system": d["source"],
            "published_at": d["published_at"],
            "title": "",
            "content": "".join(
                p.text for p in sorted(passages, key=lambda p: p.start) if p.document_id == d["id"]
            ),
        }
        for d in documents.values()
    ]
    expected = assign_splits(
        records,
        held_out_source=bundle["protocol"]["held_out_source"],
        cutoff=bundle["protocol"]["cutoff"],
    )
    if expected != {d["id"]: d["split"] for d in documents.values()}:
        raise ValueError("Split assignments do not match the frozen protocol")
    for candidate in candidates:
        canonical = Candidate.create(
            candidate.document_id,
            candidate.subject,
            candidate.predicate,
            candidate.object,
            candidate.subject_label,
            candidate.object_label,
        )
        if canonical != candidate or candidate.document_id not in documents:
            raise ValueError("Invalid candidate identity or document")
    for document_id, document in documents.items():
        chunks = sorted(
            (p for p in passages if p.document_id == document_id), key=lambda p: p.start
        )
        text = "".join(p.text for p in chunks)
        if not chunks or fingerprint(text) != document["document_hash"]:
            raise ValueError("Passage content does not match document hash")
        offset = 0
        for passage in chunks:
            if (
                passage.start != offset
                or passage.end != offset + len(passage.text)
                or passage.document_hash != document["document_hash"]
                or passage.passage_id
                != fingerprint([document_id, passage.document_hash, passage.start, passage.end])
                or (passage.source, passage.url, passage.published_at)
                != (document["source"], document["url"], document["published_at"])
            ):
                raise ValueError("Invalid passage provenance or offsets")
            offset = passage.end
    if any(p.document_id not in documents for p in passages):
        raise ValueError("Passage refers to unknown document")
    return candidates, passages


def annotation_context(candidate: Candidate, document: dict, passages: list[Passage]) -> dict:
    """Immutable fields describing the relation and source shown to its reviewer."""
    return {
        "candidate_id": candidate.candidate_id,
        "subject": candidate.subject_label,
        "relation": candidate.predicate.rsplit("#", 1)[-1],
        "object": candidate.object_label,
        "source_url": document["url"],
        "published_at": document["published_at"],
        "passages": json.dumps(
            [
                {"passage_id": p.passage_id, "text": p.text}
                for p in passages
                if p.document_id == candidate.document_id
            ],
            ensure_ascii=False,
        ),
    }


def export_annotations(bundle: dict, path: Path) -> None:
    candidates, passages = validate_benchmark(bundle)
    documents = {d["id"]: d for d in bundle["documents"]}
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("x", newline="", encoding="utf-8") as stream:
        writer = csv.DictWriter(stream, fieldnames=ANNOTATION_FIELDS)
        writer.writeheader()
        for candidate in sorted(candidates, key=lambda c: fingerprint(["blind", c.candidate_id])):
            writer.writerow(
                annotation_context(candidate, documents[candidate.document_id], passages)
            )


def load_annotations(bundle: dict, path: Path) -> dict[str, dict]:
    candidates, passages = validate_benchmark(bundle)
    index = {c.candidate_id: c for c in candidates}
    documents = {d["id"]: d for d in bundle["documents"]}
    passage_index = {p.passage_id: p for p in passages}
    reviewed = {}
    with path.open(newline="", encoding="utf-8-sig") as stream:
        reader = csv.DictReader(stream)
        if (
            reader.fieldnames is None
            or len(reader.fieldnames) != len(ANNOTATION_FIELDS)
            or set(reader.fieldnames) != set(ANNOTATION_FIELDS)
        ):
            raise ValueError("Annotation CSV headers must match the exported fields exactly")
        for row in reader:
            if None in row or any(value is None for value in row.values()):
                raise ValueError("Annotation row has missing or extra fields")
            candidate_id = row["candidate_id"]
            if candidate_id not in index or candidate_id in reviewed:
                raise ValueError("Unknown or duplicate annotation candidate")
            candidate = index[candidate_id]
            expected = annotation_context(candidate, documents[candidate.document_id], passages)
            for field, value in expected.items():
                if row[field] != value:
                    raise ValueError(f"Annotation context differs from frozen benchmark: {field}")
            if row["label"] not in ANNOTATION_LABELS:
                raise ValueError(
                    "Every candidate needs a human judgment; blank labels cannot be scored"
                )
            if not row["annotator"].strip() or not row["rationale"].strip():
                raise ValueError("Human judgments require reviewer identity and rationale")
            annotated = date.fromisoformat(row["annotated_at"])
            if annotated > date.today():
                raise ValueError("Annotation date cannot be in the future")
            passage = passage_index.get(row["evidence_passage_id"])
            if (
                passage is None
                or passage.document_id != index[candidate_id].document_id
                or not row["evidence_quote"].strip()
                or row["evidence_quote"] not in passage.text
            ):
                raise ValueError(
                    "Human judgments need a verbatim quotation from their source document"
                )
            reviewed[candidate_id] = row
    if set(reviewed) != set(index):
        raise ValueError("Annotations must cover the entire frozen candidate pool")
    return reviewed
