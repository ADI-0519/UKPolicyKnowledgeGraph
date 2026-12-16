import pytest

from src.relation_study import build_parser, run


def test_apply_requires_separate_audit_and_graph_paths(tmp_path):
    args = build_parser().parse_args(["apply", "--output", str(tmp_path / "audit.ttl")])
    with pytest.raises(ValueError, match="audit and Turtle"):
        run(args)
    assert not list(tmp_path.iterdir())


@pytest.mark.parametrize(
    "command,options",
    [
        ("predict", ["--benchmark", "same.json", "--predictions", "same.json"]),
        ("evaluate", ["--benchmark", "same.json", "--output", "same.json"]),
        ("evaluate", ["--annotations", "same.json", "--output", "same.json"]),
        ("apply", ["--predictions", "same.json", "--output", "same.json"]),
        ("apply", ["--kg", "same.ttl", "--output", "same.json"]),
    ],
)
def test_outputs_cannot_overwrite_experiment_inputs(command, options):
    args = build_parser().parse_args([command, *options])
    with pytest.raises(ValueError, match="must not overwrite"):
        run(args)
