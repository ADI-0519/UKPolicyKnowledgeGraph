from dataclasses import replace

import pytest
from rdflib import RDF, Literal

from src.build_ontology import NEWS, SCHEMA, build_ontology
from src.relation_grounding import (
    Candidate,
    apply_accepted,
    assess,
    heuristic_prediction,
    ontology_violations,
    retrieve,
    split_passages,
)


@pytest.fixture
def relation_case():
    graph = build_ontology()
    graph.add((NEWS.event, RDF.type, NEWS.GovernmentPolicyEvent))
    graph.add((NEWS.actor, RDF.type, NEWS.PoliticalActor))
    graph.add((NEWS.actor, SCHEMA.name, Literal("Jane Smith")))
    candidate = Candidate.create(
        "doc", NEWS.event, NEWS.involvesActor, NEWS.actor, "Housing plan", "Jane Smith"
    )
    passages = split_passages(
        {
            "id": "doc",
            "title": "Housing plan",
            "source_system": "govuk",
            "url": "https://www.gov.uk/example",
            "published_at": "2026-03-25",
            "content": "Jane Smith announced the Housing plan.",
        }
    )
    prediction = heuristic_prediction(candidate, passages)
    return graph, candidate, passages, prediction


def test_passages_preserve_offsets_and_change_identity_with_content(relation_case):
    _, _, passages, _ = relation_case
    assert passages[0].text[passages[0].start : passages[0].end] == passages[0].text
    record = {
        "id": "x",
        "title": "abc",
        "content": "defghijkl",
        "source_system": "govuk",
        "url": "https://www.gov.uk/x",
        "published_at": "2026-03-25",
    }
    chunks = split_passages(record, width=4)
    assert "".join(p.text for p in chunks) == "abc\ndefghijkl"
    assert all(("abc\ndefghijkl")[p.start : p.end] == p.text for p in chunks)
    assert split_passages({**record, "content": "changed"})[0].passage_id != chunks[0].passage_id


def test_subclass_and_exact_evidence_are_accepted_without_mutating_input(relation_case):
    graph, candidate, passages, prediction = relation_case
    assert ontology_violations(graph, candidate) == []
    decision = assess(graph, candidate, prediction, retrieve(candidate, passages))
    enriched = apply_accepted(graph, [candidate], [decision])
    assert decision["accepted"]
    assert (NEWS.event, NEWS.involvesActor, NEWS.actor) in enriched
    assert (NEWS.event, NEWS.involvesActor, NEWS.actor) not in graph


@pytest.mark.parametrize(
    "changes,reason",
    [
        ({"quote": "Invented quotation"}, "quote_not_verbatim"),
        ({"quote": ""}, "quote_not_verbatim"),
        ({"passage_id": "invented"}, "citation_not_retrieved"),
        ({"verdict": "unsupported"}, "evidence_unsupported"),
        ({"verdict": "uncertain"}, "evidence_uncertain"),
        ({"proposed": False}, "not_proposed"),
    ],
)
def test_evidence_fails_closed(relation_case, changes, reason):
    graph, candidate, passages, prediction = relation_case
    decision = assess(graph, candidate, {**prediction, **changes}, passages)
    assert not decision["accepted"]
    assert reason in decision["reasons"]


def test_retrieval_and_citations_cannot_cross_document_boundary(relation_case):
    graph, candidate, passages, prediction = relation_case
    foreign = replace(passages[0], document_id="other")
    assert retrieve(candidate, [foreign]) == []
    assert "citation_not_retrieved" in assess(graph, candidate, prediction, [foreign])["reasons"]


def test_ontology_checks_actual_type_and_predicate(relation_case):
    graph, candidate, passages, prediction = relation_case
    wrong = replace(candidate, object=str(NEWS.event))
    assert "range_mismatch" in ontology_violations(graph, wrong)
    assert ontology_violations(graph, replace(candidate, predicate=str(NEWS.unknown))) == [
        "undeclared_relation"
    ]
    assert assess(graph, wrong, prediction, passages, ontology=False)["accepted"]
    assert not assess(graph, wrong, prediction, passages)["accepted"]


@pytest.mark.parametrize("confidence", [float("nan"), float("inf"), -0.1, 1.1, True])
def test_invalid_confidence_is_rejected(relation_case, confidence):
    graph, candidate, passages, prediction = relation_case
    with pytest.raises(ValueError, match="confidence"):
        assess(graph, candidate, {**prediction, "confidence": confidence}, passages)


def test_literal_quote_does_not_claim_semantic_entailment(relation_case):
    graph, candidate, passages, prediction = relation_case
    # A model can still be wrong about support: the benchmark must measure that.
    denied = replace(passages[0], text="Jane Smith did not announce the Housing plan.")
    prediction = {**prediction, "verdict": "unsupported", "quote": denied.text}
    assert not assess(graph, candidate, prediction, [denied])["accepted"]
    assert heuristic_prediction(candidate, [denied])["proposed"]
