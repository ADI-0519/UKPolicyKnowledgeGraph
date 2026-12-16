import csv
from dataclasses import asdict

import pytest

from src.relation_benchmark import (
    assign_splits,
    export_annotations,
    load_annotations,
    validate_benchmark,
)
from src.relation_grounding import Candidate, fingerprint, split_passages


@pytest.fixture
def study_bundle():
    records = [
        {
            "id": str(i),
            "title": f"Housing plan {i}",
            "content": f"Jane Smith announced plan {i}.",
            "url": f"https://example.com/{i}",
            "source_system": source,
            "published_at": published,
        }
        for i, (source, published) in enumerate(
            [("govuk", "2026-03-25"), ("guardian", "2026-03-26"), ("govuk", "2026-04-20")]
        )
    ]
    splits = assign_splits(records, held_out_source="guardian", cutoff="2026-04-08")
    passages = [p for r in records for p in split_passages(r)]
    candidates = [
        Candidate.create(
            r["id"],
            f"https://example.com/event/{r['id']}",
            "http://example.org/news#involvesActor",
            "https://example.com/actor",
            r["title"],
            "Jane Smith",
        )
        for r in records
    ]
    body = {
        "schema_version": 1,
        "protocol": {
            "held_out_source": "guardian",
            "cutoff": "2026-04-08",
            "retrieval_limit": 3,
            "thresholds": [0.0, 0.5, 1.0],
        },
        "documents": [
            {
                "id": r["id"],
                "url": r["url"],
                "source": r["source_system"],
                "published_at": r["published_at"],
                "split": splits[r["id"]],
                "document_hash": split_passages(r)[0].document_hash,
            }
            for r in records
        ],
        "candidates": [asdict(c) for c in candidates],
        "passages": [asdict(p) for p in passages],
    }
    return {**body, "benchmark_hash": fingerprint(body)}


def test_benchmark_validates_content_and_source_temporal_splits(study_bundle):
    candidates, passages = validate_benchmark(study_bundle)
    assert len(candidates) == len(passages) == 3
    study_bundle["passages"][0]["text"] += "tampered"
    with pytest.raises(ValueError, match="hash mismatch"):
        validate_benchmark(study_bundle)


def test_duplicate_text_cannot_cross_splits():
    records = [
        {
            "id": str(i),
            "title": "Same story",
            "content": "Identical body",
            "url": f"https://example.com/{i}",
            "source_system": source,
            "published_at": published,
        }
        for i, (source, published) in enumerate(
            [("govuk", "2026-03-25"), ("guardian", "2026-03-26"), ("govuk", "2026-04-20")]
        )
    ]
    with pytest.raises(ValueError, match="crosses"):
        assign_splits(records, held_out_source="guardian", cutoff="2026-04-08")


def test_annotation_export_is_blank_and_does_not_overwrite(study_bundle, tmp_path):
    path = tmp_path / "annotations.csv"
    export_annotations(study_bundle, path)
    with path.open(encoding="utf-8", newline="") as stream:
        rows = list(csv.DictReader(stream))
    assert all(not row["label"] and not row["annotator"] for row in rows)
    assert "confidence" not in rows[0] and "split" not in rows[0]
    with pytest.raises(FileExistsError):
        export_annotations(study_bundle, path)
    with pytest.raises(ValueError, match="human judgment"):
        load_annotations(study_bundle, path)


def test_annotation_import_requires_identity_and_complete_pool(study_bundle, tmp_path):
    path = tmp_path / "annotations.csv"
    export_annotations(study_bundle, path)
    with path.open(encoding="utf-8", newline="") as stream:
        rows = list(csv.DictReader(stream))
    candidates, passages = validate_benchmark(study_bundle)
    for row in rows:
        candidate = next(c for c in candidates if c.candidate_id == row["candidate_id"])
        passage = next(p for p in passages if p.document_id == candidate.document_id)
        row.update(
            label="supported",
            evidence_passage_id=passage.passage_id,
            evidence_quote=passage.text,
            annotator="synthetic-test-reviewer",
            annotated_at="2026-04-22",
            rationale="Synthetic fixture only",
        )

    def save(rows_to_save):
        with path.open("w", encoding="utf-8", newline="") as stream:
            writer = csv.DictWriter(stream, fieldnames=rows[0].keys())
            writer.writeheader()
            writer.writerows(rows_to_save)

    save(rows)
    assert len(load_annotations(study_bundle, path)) == 3
    save(rows[:-1])
    with pytest.raises(ValueError, match="entire frozen"):
        load_annotations(study_bundle, path)
    rows[0]["annotator"] = ""
    save(rows)
    with pytest.raises(ValueError, match="identity"):
        load_annotations(study_bundle, path)
