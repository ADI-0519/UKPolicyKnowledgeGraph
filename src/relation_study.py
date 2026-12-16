"""Commands for the passage-grounded relation study, separate from legacy enrichment."""

import argparse
from pathlib import Path

from rdflib import Graph

from src.data_collection import load_cached_sources
from src.data_normalisation import normalise_collected_sources
from src.evaluate_relations import evaluate, predict, validate_predictions
from src.relation_benchmark import (
    export_annotations,
    load_annotations,
    prepare_benchmark,
    read_json,
    validate_benchmark,
    write_json,
)
from src.relation_grounding import apply_accepted, assess, graph_fingerprint, retrieve


def build_parser():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    prepare = commands.add_parser(
        "prepare", help="Freeze candidates and export blank human judgments"
    )
    prepare.add_argument("--kg", type=Path, default=Path("kg/generated/prototype_kg.ttl"))
    prepare.add_argument(
        "--held-out-source", choices=("guardian", "parliament", "govuk"), default="guardian"
    )
    prepare.add_argument("--cutoff", default="2026-04-08")
    prepare.add_argument("--per-split", type=int, default=5)
    prepare.add_argument("--alternatives", type=int, default=2)
    prepare.add_argument("--output", type=Path, default=Path(".local/study"))
    annotate = commands.add_parser(
        "annotate", help="Export a blinded sheet from a frozen benchmark"
    )
    annotate.add_argument(
        "--benchmark", type=Path, default=Path("data/evaluation/relations/v1.json")
    )
    annotate.add_argument("--output", type=Path, default=Path(".local/study/annotations.csv"))
    for name in ("predict", "evaluate", "apply"):
        command = commands.add_parser(name)
        command.add_argument(
            "--benchmark", type=Path, default=Path("data/evaluation/relations/v1.json")
        )
        command.add_argument(
            "--predictions", type=Path, default=Path(".local/study/predictions.json")
        )
        if name == "predict":
            command.add_argument("--cache", type=Path, default=Path(".local/study/cache"))
            command.add_argument(
                "--live", action="store_true", help="Allow paid API requests for cache misses"
            )
        else:
            command.add_argument("--kg", type=Path, default=Path("kg/generated/prototype_kg.ttl"))
            command.add_argument("--output", type=Path, default=Path(f".local/study/{name}.json"))
        if name == "evaluate":
            command.add_argument(
                "--annotations", type=Path, default=Path(".local/study/annotations.csv")
            )
        if name == "apply":
            command.add_argument("--threshold", type=float, default=0.5)
    return parser


def run(args):
    if args.command == "apply" and args.output.suffix.lower() != ".json":
        raise ValueError(
            "Apply output must end in .json so the audit and Turtle graph are separate"
        )
    if args.command in {"predict", "evaluate", "apply"}:
        inputs = [args.benchmark]
        outputs = [args.predictions] if args.command == "predict" else [args.output]
        if args.command != "predict":
            inputs.extend([args.predictions, args.kg])
        if args.command == "evaluate":
            inputs.append(args.annotations)
        if args.command == "apply":
            outputs.append(args.output.with_suffix(".ttl"))
        if {p.resolve() for p in inputs} & {p.resolve() for p in outputs}:
            raise ValueError(
                "Study outputs must not overwrite benchmark, predictions, annotations or input graph"
            )
    if args.command == "annotate":
        export_annotations(read_json(args.benchmark), args.output)
        return
    if args.command == "prepare":
        bundle_path, annotation_path = (
            args.output / "benchmark.json",
            args.output / "annotations.csv",
        )
        if bundle_path.exists() or annotation_path.exists():
            raise ValueError(
                "Study already exists; choose a new --output directory to preserve the frozen pool"
            )
        graph = Graph().parse(args.kg, format="turtle")
        records = normalise_collected_sources(load_cached_sources(), enforce_date_window=False)
        bundle = prepare_benchmark(
            graph,
            records,
            held_out_source=args.held_out_source,
            cutoff=args.cutoff,
            per_split=args.per_split,
            alternatives=args.alternatives,
        )
        export_annotations(bundle, annotation_path)
        write_json(bundle_path, bundle)
        print(
            f"Prepared {len(bundle['candidates'])} candidates. Human judgments are blank: {annotation_path}"
        )
        return
    bundle = read_json(args.benchmark)
    if args.command == "predict":
        write_json(args.predictions, predict(bundle, args.cache, live=args.live))
        return
    predictions = read_json(args.predictions)
    graph = Graph().parse(args.kg, format="turtle")
    if args.command == "evaluate":
        annotations = load_annotations(bundle, args.annotations)
        write_json(args.output, evaluate(graph, bundle, annotations, predictions))
        return
    candidates, passages = validate_benchmark(bundle)
    if graph_fingerprint(graph) != bundle["graph_hash"]:
        raise ValueError("Input graph does not match frozen benchmark")
    index = validate_predictions(bundle, predictions)
    decisions = [
        assess(
            graph,
            c,
            index[c.candidate_id]["response"],
            retrieve(c, passages, limit=bundle["protocol"]["retrieval_limit"]),
            threshold=args.threshold,
        )
        for c in candidates
    ]
    enriched = apply_accepted(graph, candidates, decisions)
    added = len(enriched - graph)
    write_json(
        args.output,
        {
            "benchmark_hash": bundle["benchmark_hash"],
            "predictions_hash": predictions["predictions_hash"],
            "threshold": args.threshold,
            "input_graph_hash": bundle["graph_hash"],
            "output_graph_hash": graph_fingerprint(enriched),
            "added_triples": added,
            "decisions": decisions,
        },
    )
    enriched.serialize(args.output.with_suffix(".ttl"), format="turtle")
    print(f"Added {added} new triples; existing graph triples were retained without revalidation.")


def main():
    parser = build_parser()
    args = parser.parse_args()
    try:
        run(args)
    except (ValueError, OSError, KeyError) as exc:
        parser.exit(2, f"relation-study: {exc}\n")


if __name__ == "__main__":
    main()
