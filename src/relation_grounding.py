"""Source-passage retrieval and closed-world checks for candidate KG relations."""

import hashlib
import json
import math
import re
from collections import Counter
from dataclasses import asdict, dataclass

from rdflib import OWL, RDF, RDFS, Graph, URIRef
from rdflib.compare import to_canonical_graph

from src.build_ontology import NEWS

RELATIONS = (NEWS.involvesActor, NEWS.involvesGovernmentBody, NEWS.concernsPolicyTopic)


def fingerprint(value) -> str:
    encoded = json.dumps(value, sort_keys=True, ensure_ascii=False, allow_nan=False)
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


def graph_fingerprint(graph: Graph) -> str:
    return fingerprint(
        sorted(tuple(term.n3() for term in triple) for triple in to_canonical_graph(graph))
    )


@dataclass(frozen=True)
class Passage:
    passage_id: str
    document_id: str
    source: str
    url: str
    published_at: str
    document_hash: str
    start: int
    end: int
    text: str


@dataclass(frozen=True)
class Candidate:
    candidate_id: str
    document_id: str
    subject: str
    predicate: str
    object: str
    subject_label: str
    object_label: str

    @classmethod
    def create(cls, document_id, subject, predicate, object_, subject_label, object_label):
        values = [str(v) for v in (document_id, subject, predicate, object_)]
        return cls(fingerprint(values), *values, str(subject_label), str(object_label))


def split_passages(record: dict, *, width: int = 800) -> list[Passage]:
    """Offsets refer to this exact title + normalized body, not the remote HTML."""
    if width < 1:
        raise ValueError("Passage width must be positive")
    text = record["title"] + "\n" + (record.get("content") or record.get("summary") or "")
    document_hash = fingerprint(text)
    passages = []
    for start in range(0, len(text), width):
        end = min(start + width, len(text))
        passage_id = fingerprint([record["id"], document_hash, start, end])
        passages.append(
            Passage(
                passage_id,
                record["id"],
                record["source_system"],
                record["url"],
                record["published_at"],
                document_hash,
                start,
                end,
                text[start:end],
            )
        )
    return passages


def tokens(text: str) -> set[str]:
    return set(re.findall(r"[a-z0-9]+", text.casefold()))


def retrieve(candidate: Candidate, passages: list[Passage], *, limit: int = 3) -> list[Passage]:
    """Rank only the candidate's source document; tie breaks are stable."""
    if limit < 1:
        raise ValueError("Retrieval limit must be positive")
    eligible = [p for p in passages if p.document_id == candidate.document_id]
    terms = {p.passage_id: tokens(p.text) for p in eligible}
    frequency = Counter(t for ts in terms.values() for t in ts)
    query = tokens(candidate.subject_label + " " + candidate.object_label)

    def score(passage):
        return sum(
            math.log(1 + len(eligible) / frequency[t]) for t in query & terms[passage.passage_id]
        )

    ranked = sorted(
        ((score(p), p) for p in eligible),
        key=lambda item: (-item[0], item[1].start, item[1].passage_id),
    )
    return [passage for relevance, passage in ranked if relevance > 0][:limit]


def type_closure(graph: Graph, node: URIRef) -> set[URIRef]:
    found = set(graph.objects(node, RDF.type))
    pending = list(found)
    while pending:
        for parent in graph.objects(pending.pop(), RDFS.subClassOf):
            if parent not in found:
                found.add(parent)
                pending.append(parent)
    return found


def ontology_violations(graph: Graph, candidate: Candidate) -> list[str]:
    """Use declared domains/ranges as validation constraints, not type inference."""
    subject, predicate, object_ = map(
        URIRef, (candidate.subject, candidate.predicate, candidate.object)
    )
    if predicate not in RELATIONS or (predicate, RDF.type, OWL.ObjectProperty) not in graph:
        return ["undeclared_relation"]
    reasons = []
    for node, constraint, label in (
        (subject, RDFS.domain, "domain"),
        (object_, RDFS.range, "range"),
    ):
        required = set(graph.objects(predicate, constraint))
        types = type_closure(graph, node)
        if not required or not required <= types:
            reasons.append(label + "_mismatch")
        if any(
            (a, OWL.disjointWith, b) in graph or (b, OWL.disjointWith, a) in graph
            for a in types
            for b in types
        ):
            reasons.append(label + "_disjoint_types")
    if subject == object_ and (predicate, RDF.type, OWL.IrreflexiveProperty) in graph:
        reasons.append("irreflexive_relation")
    return reasons


def validate_prediction(prediction: dict) -> None:
    if type(prediction.get("proposed")) is not bool:
        raise ValueError("Prediction requires a boolean proposed decision")
    confidence = prediction.get("confidence")
    if (
        type(confidence) not in (float, int)
        or not math.isfinite(confidence)
        or not 0 <= confidence <= 1
    ):
        raise ValueError("Prediction confidence must be finite and in [0, 1]")
    if prediction.get("verdict") not in {"supported", "unsupported", "uncertain"}:
        raise ValueError("Invalid evidence verdict")
    for field in ("passage_id", "quote", "rationale"):
        if not isinstance(prediction.get(field), str):
            raise ValueError(f"Prediction requires string {field}")


def evidence_violations(
    candidate: Candidate, prediction: dict, retrieved: list[Passage]
) -> list[str]:
    reasons = []
    if prediction["verdict"] != "supported":
        reasons.append("evidence_" + prediction["verdict"])
    passage = next(
        (
            p
            for p in retrieved
            if p.passage_id == prediction["passage_id"] and p.document_id == candidate.document_id
        ),
        None,
    )
    if passage is None:
        reasons.append("citation_not_retrieved")
    elif not prediction["quote"].strip() or prediction["quote"] not in passage.text:
        reasons.append("quote_not_verbatim")
    return reasons


def assess(
    graph: Graph,
    candidate: Candidate,
    prediction: dict,
    retrieved: list[Passage],
    *,
    threshold: float = 0.5,
    evidence: bool = True,
    ontology: bool = True,
) -> dict:
    validate_prediction(prediction)
    if not math.isfinite(threshold) or not 0 <= threshold <= 1:
        raise ValueError("Threshold must be in [0, 1]")
    reasons = []
    if not prediction["proposed"]:
        reasons.append("not_proposed")
    if prediction["confidence"] < threshold:
        reasons.append("below_threshold")
    if evidence:
        reasons.extend(evidence_violations(candidate, prediction, retrieved))
    if ontology:
        reasons.extend(ontology_violations(graph, candidate))
    return {
        "candidate_id": candidate.candidate_id,
        "accepted": not reasons,
        "reasons": reasons,
        "retrieved_passage_ids": [p.passage_id for p in retrieved],
        "prediction": prediction,
    }


def heuristic_prediction(candidate: Candidate, retrieved: list[Passage]) -> dict:
    """Deliberately simple co-occurrence baseline; not an entailment test."""
    subject_terms, object_terms = tokens(candidate.subject_label), tokens(candidate.object_label)
    passage = None
    if subject_terms and object_terms:
        for candidate_passage in retrieved:
            passage_terms = tokens(candidate_passage.text)
            if subject_terms <= passage_terms and object_terms <= passage_terms:
                passage = candidate_passage
                break
    return {
        "proposed": passage is not None,
        "confidence": 1.0 if passage else 0.0,
        "verdict": "supported" if passage else "uncertain",
        "passage_id": passage.passage_id if passage else "",
        "quote": passage.text if passage else "",
        "rationale": "Exact label-token co-occurrence; does not resolve negation or attribution.",
    }


def apply_accepted(graph: Graph, candidates: list[Candidate], decisions: list[dict]) -> Graph:
    """Return a copy; proposals cannot create or retype entities to pass checks."""
    index = {c.candidate_id: c for c in candidates}
    enriched = Graph()
    for prefix, namespace in graph.namespaces():
        enriched.bind(prefix, namespace)
    enriched += graph
    for decision in decisions:
        candidate = index[decision["candidate_id"]]
        if decision["accepted"]:
            if ontology_violations(graph, candidate):
                raise ValueError("Cannot materialise an ontology-invalid relation")
            enriched.add(
                tuple(map(URIRef, (candidate.subject, candidate.predicate, candidate.object)))
            )
    return enriched


def serialise(items) -> list[dict]:
    return [asdict(item) for item in items]
