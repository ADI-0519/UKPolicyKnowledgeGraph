import csv

import pytest
from rdflib import RDF, Graph, Literal

from src.build_ontology import NEWS, SCHEMA, build_ontology
from src.evaluate_relations import (
    evaluate,
    predict,
    relation_metrics,
    validate_predictions,
)
from src.relation_benchmark import (
    export_annotations,
    load_annotations,
    prepare_benchmark,
    read_json,
    validate_benchmark,
    write_json,
)
from src.relation_grounding import fingerprint, heuristic_prediction
from src.relation_study import build_parser, run


@pytest.fixture
def study_case():
    """Synthetic test data, never evidence of a human-reviewed research result."""
    graph = build_ontology()
    for node, type_, name in [
        (NEWS.actor, NEWS.PoliticalActor, "Jane Smith"),
        (NEWS.body, NEWS.GovernmentDepartment, "Home Office"),
        (NEWS.topic, NEWS.PolicyTopic, "Housing"),
    ]:
        graph.add((node, RDF.type, type_))
        graph.add((node, SCHEMA.name, Literal(name)))
    records = []
    for i, (source, published) in enumerate(
        [("govuk", "2026-03-25"), ("guardian", "2026-03-26"), ("govuk", "2026-04-20")]
    ):
        event, article = NEWS[f"event/{i}"], NEWS[f"article/{i}"]
        url, title = f"https://example.com/{i}", f"Housing plan {i}"
        graph.add((event, RDF.type, NEWS.PolicyEvent))
        graph.add((event, SCHEMA.name, Literal(title)))
        graph.add((event, NEWS.reportedByArticle, article))
        graph.add((article, NEWS.articleURL, Literal(url)))
        records.append(
            {
                "id": str(i),
                "title": title,
                "url": url,
                "source_system": source,
                "published_at": published,
                "content": f"Jane Smith announced Housing plan {i} with the Home Office.",
            }
        )
    bundle = prepare_benchmark(
        graph, records, held_out_source="guardian", cutoff="2026-04-08", per_split=1, alternatives=1
    )
    return graph, records, bundle


def fake_request(instructions, input_, response_format):
    import json

    from src.relation_grounding import Candidate, Passage

    payload = json.loads(input_)
    return heuristic_prediction(
        Candidate(**payload["candidate"]), [Passage(**p) for p in payload["passages"]]
    )


def test_precision_coverage_and_uncertain_denominators():
    metrics = relation_metrics(
        {"a": "supported", "b": "unsupported", "c": "uncertain", "d": "supported"}, {"a", "b", "c"}
    )
    assert metrics["precision_adjudicated"] == 0.5
    assert metrics["acceptance_coverage"] == 0.75
    assert metrics["recall_supported_candidates"] == 0.5
    assert metrics["precision_lower_bound"] == 1 / 3
    assert metrics["precision_upper_bound"] == 2 / 3
    assert relation_metrics({"a": "supported"}, set())["precision_adjudicated"] is None


@pytest.mark.parametrize("label", ["", "support", "Supported", "unknown", None, True])
def test_relation_metrics_rejects_invalid_labels_even_when_not_accepted(label):
    with pytest.raises(ValueError, match="Relation labels"):
        relation_metrics({"a": "supported", "b": label}, {"a"})


def test_cache_replay_makes_no_new_calls_and_rejects_incomplete_predictions(
    study_case, tmp_path, monkeypatch
):
    _, _, bundle = study_case
    with pytest.raises(ValueError, match="No cached prediction"):
        predict(bundle, tmp_path)
    calls = []

    def request(*args):
        calls.append(args)
        return fake_request(*args)

    monkeypatch.setattr("src.evaluate_relations.request_structured_output", request)
    predictions = predict(bundle, tmp_path, live=True)
    assert len(calls) == len(bundle["candidates"])
    assert predict(bundle, tmp_path) == predictions
    assert len(calls) == len(bundle["candidates"])
    predictions["predictions"].pop()
    body = {k: v for k, v in predictions.items() if k != "predictions_hash"}
    predictions["predictions_hash"] = fingerprint(body)
    with pytest.raises(ValueError, match="every candidate"):
        validate_predictions(bundle, predictions)


def test_paired_ablations_reuse_predictions_and_detect_wrong_types(
    study_case, tmp_path, monkeypatch
):
    graph, _, bundle = study_case

    def propose_everything(instructions, input_, response_format):
        import json

        passage = json.loads(input_)["passages"][0]
        return {
            "proposed": True,
            "confidence": 1.0,
            "verdict": "supported",
            "passage_id": passage["passage_id"],
            "quote": passage["text"],
            "rationale": "Intentionally over-permissive synthetic model",
        }

    monkeypatch.setattr("src.evaluate_relations.request_structured_output", propose_everything)
    predictions = predict(bundle, tmp_path, live=True)
    candidates, _ = validate_benchmark(bundle)
    annotations = {c.candidate_id: {"label": "supported"} for c in candidates}
    # Test labels deliberately cover the entire synthetic pool; they are not human labels.
    report = evaluate(graph, bundle, annotations, predictions)
    assert len(report["results"]) == 3 * (1 + 4 * len(bundle["protocol"]["thresholds"]))
    for row in report["results"]:
        for breakdown in (row["by_source"], row["by_schema"]):
            for count in (
                "candidates",
                "supported",
                "unsupported",
                "uncertain",
                "accepted",
                "true_positives",
                "false_positives",
                "false_negatives",
                "accepted_uncertain",
            ):
                assert sum(group[count] for group in breakdown.values()) == row[count]
        assert row["by_schema"]["valid"]["candidates"] == 3
        assert row["by_schema"]["invalid"]["candidates"] == 3
        present_source = "guardian" if row["split"] == "source_holdout" else "govuk"
        absent_source = "govuk" if present_source == "guardian" else "guardian"
        assert row["by_source"][present_source]["candidates"] == row["candidates"]
        assert row["by_source"][absent_source]["candidates"] == 0
    raw = next(
        r
        for r in report["results"]
        if r["system"] == "llm"
        and r["ablation"] == "raw"
        and r["threshold"] == 0.5
        and r["split"] == "development"
    )
    combined = next(
        r
        for r in report["results"]
        if r["system"] == "llm"
        and r["ablation"] == "combined"
        and r["threshold"] == 0.5
        and r["split"] == "development"
    )
    assert raw["accepted"] > combined["accepted"]
    graph.add((NEWS.extra, RDF.type, NEWS.PolicyTopic))
    with pytest.raises(ValueError, match="graph differs"):
        evaluate(graph, bundle, annotations, predictions)


def test_cli_offline_end_to_end_with_explicitly_synthetic_judgments(
    study_case, tmp_path, monkeypatch
):
    graph, _, bundle = study_case
    parser = build_parser()
    benchmark = tmp_path / "benchmark.json"
    prediction_path = tmp_path / "predictions.json"
    cache = tmp_path / "cache"
    kg = tmp_path / "input.ttl"
    annotations = tmp_path / "annotations.csv"
    report = tmp_path / "report.json"
    graph.serialize(kg, format="turtle")
    write_json(benchmark, bundle)
    monkeypatch.setattr("src.evaluate_relations.request_structured_output", fake_request)
    predict(bundle, cache, live=True)
    monkeypatch.setattr(
        "src.evaluate_relations.request_structured_output",
        lambda *args: pytest.fail("Offline replay attempted a live request"),
    )
    run(
        parser.parse_args(
            [
                "predict",
                "--benchmark",
                str(benchmark),
                "--predictions",
                str(prediction_path),
                "--cache",
                str(cache),
            ]
        )
    )
    export_annotations(bundle, annotations)
    with annotations.open(newline="", encoding="utf-8") as stream:
        rows = list(csv.DictReader(stream))
    candidates, passages = validate_benchmark(bundle)
    for row in rows:
        candidate = next(c for c in candidates if c.candidate_id == row["candidate_id"])
        passage = next(p for p in passages if p.document_id == candidate.document_id)
        row.update(
            label="supported",
            evidence_passage_id=passage.passage_id,
            evidence_quote=passage.text,
            annotator="synthetic-test-only",
            annotated_at="2026-04-22",
            rationale="Synthetic assertion, not human data",
        )
    with annotations.open("w", newline="", encoding="utf-8") as stream:
        writer = csv.DictWriter(stream, fieldnames=rows[0].keys())
        writer.writeheader()
        writer.writerows(rows)
    assert len(load_annotations(bundle, annotations)) == len(candidates)
    run(
        parser.parse_args(
            [
                "evaluate",
                "--benchmark",
                str(benchmark),
                "--predictions",
                str(prediction_path),
                "--annotations",
                str(annotations),
                "--kg",
                str(kg),
                "--output",
                str(report),
            ]
        )
    )
    assert read_json(report)["results"]
    run(
        parser.parse_args(
            [
                "apply",
                "--benchmark",
                str(benchmark),
                "--predictions",
                str(prediction_path),
                "--kg",
                str(kg),
                "--output",
                str(tmp_path / "audit.json"),
            ]
        )
    )
    output = Graph().parse(tmp_path / "audit.ttl", format="turtle")
    assert len(output) > len(graph)
    assert all(
        "reasons" in decision for decision in read_json(tmp_path / "audit.json")["decisions"]
    )
