"""Tests for CLI presentation."""

import argparse
import re
import sys
from unittest.mock import Mock

import pytest

import cli


@pytest.mark.parametrize("command", ["generate", "batch"])
@pytest.mark.parametrize("configured", [None, False, True])
@pytest.mark.parametrize("evidence", [None, "contextual", "silhouette"])
def test_local_engraving_evidence_uses_existing_config_precedence(
    tmp_path, command, configured, evidence,
):
    import json
    from services.engraving_local_config import canonical_mode, resolve_config

    arguments = ["engraving", command]
    if command == "generate":
        arguments += ["--source", "silhouette.json"]
    config_path = None
    if configured is not None:
        config_path = tmp_path / "engraving.json"
        config_path.write_text(json.dumps({"evidence": {"use_source_frame": configured}}))
        arguments += ["--config", str(config_path)]
    if evidence is not None:
        arguments += ["--evidence", evidence]
    args = cli.build_parser(read_preferences=False).parse_args(arguments)
    config = cli._local_engraving_config(args)
    expected = resolve_config(config_path)
    if evidence is not None:
        expected["evidence"]["use_source_frame"] = evidence == "contextual"
    assert config == expected
    assert canonical_mode(config) == ("frame" if config["evidence"]["use_source_frame"] else "isolated")
    assert args.approved_resource_edit is True


@pytest.mark.parametrize("arguments", [
    ["generate", "--source", "silhouette.json", "--link", "--force"],
    ["batch", "--verbose", "--notify", "--link"],
    ["reprocess", "--source", "engraving-frame.json", "--link"],
    ["link-run", "--instance-id", "fixture", "--provider", "local", "--run-number", "1"],
    ["publish-run", "--instance-id", "fixture", "--provider", "local", "--run-number", "1"],
])
def test_ordinary_engraving_cli_authorizes_existing_writer_without_public_flag(arguments):
    args = cli.build_parser(read_preferences=False).parse_args(["engraving", *arguments])
    assert args.approved_resource_edit is True
    assert "--approved-resource-edit" not in args._parser.format_help()


def test_mosaic_initial_navigation_arguments_reach_the_window(monkeypatch, tmp_path):
    parser = cli.build_parser(read_preferences=False)
    args = parser.parse_args([
        "visualizer", "mosaic", "--media", "gameplay", "--filename", "clip.mp4",
        "--field", "wearing", "--shot-type", "diegetic",
    ])
    opened = Mock()
    monkeypatch.setattr("visualizers.mosaic_visualizer.run_visualizer", opened)
    monkeypatch.setattr(cli.prefs, "get", lambda *args: str(tmp_path))
    cli._mosaic_visualizer(args)
    opened.assert_called_once_with(
        str(tmp_path), media_type="gameplay", initial_field="wearing",
        shot_type="diegetic", initial_title="clip.mp4",
    )


def test_palette_default_scope_is_restorable_but_explicit_media_wins():
    parser = cli.build_parser(read_preferences=False)
    assert parser.parse_args(["visualizer", "palette"]).media is None
    assert parser.parse_args(["visualizer", "palette", "--media", "movie"]).media == "movie"


@pytest.mark.parametrize("arguments", [
    ["migration", "status"],
    ["index", "annotations", "migrate-names"],
    ["annotate", "migrate"],
    ["shotlist", "migrate"],
    ["engraving", "migrate-provenance"],
    ["silhouette", "archive"],
    ["silhouette", "inspect-reference"],
    ["index", "silhouette", "provenance"],
    ["index", "silhouette", "canonical-search-audit"],
    ["index", "silhouette", "canonical-search-provenance"],
    ["index", "silhouette", "deassign"],
    ["index", "silhouette", "recheck"],
    ["index", "silhouette", "list", "field", "--provenance-state", "valid"],
    ["engraving", "list", "--provenance-state", "unverifiable"],
])
def test_retired_migration_commands_are_resource_free_errors(
    arguments, resource_free_cli, monkeypatch, capsys,
):
    monkeypatch.setattr(sys, "argv", ["crossing", *arguments])
    with pytest.raises(SystemExit) as result:
        cli.main()
    assert result.value.code == 2
    assert "usage: crossing" in capsys.readouterr().err
    resource_free_cli.assert_not_called()


@pytest.mark.parametrize("options, error", [
    (["--provider", "prepare"], "invalid choice"),
])
def test_engraving_generation_rejects_unsupported_provider(
    options, error, resource_free_cli, monkeypatch, capsys,
):
    monkeypatch.setattr(sys, "argv", ["crossing", "engraving", "generate", "--source", "silhouette.json", *options])
    with pytest.raises(SystemExit) as result:
        cli.main()
    assert result.value.code == 2
    assert error in capsys.readouterr().err
    resource_free_cli.assert_not_called()


@pytest.mark.parametrize("command", ["generate", "batch"])
@pytest.mark.parametrize("provider", [None, "local", "openai"])
def test_engraving_provider_dispatch_reuses_existing_operations(monkeypatch, command, provider):
    arguments = ["engraving", command]
    if command == "generate":
        arguments += ["--source", "silhouette.json"]
    if provider is not None:
        arguments += ["--provider", provider]
    args = cli.build_parser(read_preferences=False).parse_args(arguments)
    selected = Mock()
    other = Mock(side_effect=AssertionError("Unexpected provider dispatch"))
    local = provider != "openai"
    local_handler = "_engraving_local_generate" if command == "generate" else "_engraving_local_batch"
    remote_handler = "_engraving_generate" if command == "generate" else "_engraving_batch"
    monkeypatch.setattr(cli, local_handler, selected if local else other)
    monkeypatch.setattr(cli, remote_handler, other if local else selected)
    args.func(args)
    selected.assert_called_once_with(args)
    other.assert_not_called()
    selected.side_effect = RuntimeError("fixture generation failure")
    with pytest.raises(RuntimeError, match="fixture generation failure"):
        args.func(args)
    other.assert_not_called()


@pytest.mark.parametrize("command, options", [
    ("generate", ["--provider", "local", "--mode", "frame"]),
    ("generate", ["--model", "gpt-image-2"]),
    ("generate", ["--size", "1024x1024"]),
    ("generate", ["--provider", "openai", "--evidence", "contextual"]),
    ("generate", ["--provider", "openai", "--config", "config.json"]),
    ("generate", ["--provider", "openai", "--backend", "q8"]),
    ("generate", ["--provider", "openai", "--seed", "0"]),
    ("generate", ["--provider", "openai", "--steps", "40"]),
    ("generate", ["--provider", "openai", "--no-repair"]),
    ("generate", ["--provider", "openai", "--no-engrave"]),
    ("generate", ["--provider", "openai", "--output", "result.png"]),
    ("generate", ["--provider", "openai", "--verbose"]),
    ("batch", ["--provider", "openai", "--limit", "90"]),
    ("batch", ["--provider", "openai", "--media", "both"]),
    ("batch", ["--notify-each"]),
])
def test_engraving_rejects_unsupported_provider_options_before_resource_access(
    monkeypatch, resource_free_cli, command, options,
):
    arguments = ["crossing", "engraving", command]
    if command == "generate":
        arguments += ["--source", "silhouette.json"]
    monkeypatch.setattr(sys, "argv", [*arguments, *options])
    with pytest.raises(SystemExit) as result:
        cli.main()
    assert result.value.code == 2
    resource_free_cli.assert_not_called()


@pytest.mark.parametrize("command", ["local-generate", "local-batch"])
def test_redundant_local_prefixed_commands_are_retired(command):
    with pytest.raises(SystemExit) as result:
        cli.build_parser(read_preferences=False).parse_args(["engraving", command])
    assert result.value.code == 2


@pytest.mark.parametrize("kind", ["silhouette", "engraving"])
@pytest.mark.parametrize("options, error", [
    (["--instance-id", "bad"], "instance"),
    (["--resume", "operation"], "--apply"),
    (["--resume", "operation", "--apply"], "--approved-resource-edit"),
])
def test_resource_removal_argument_errors_are_resource_free(
    kind, options, error, resource_free_cli, monkeypatch, capsys,
):
    monkeypatch.setattr(sys, "argv", ["crossing", kind, "remove", *options])
    with pytest.raises(SystemExit) as result:
        cli.main()
    assert result.value.code == 2
    assert error in capsys.readouterr().err.lower()
    resource_free_cli.assert_not_called()


def _registered_parsers():
    pending = [((), cli.build_parser(read_preferences=False))]
    while pending:
        path, parser = pending.pop()
        yield path, parser
        for action in parser._actions:
            if isinstance(action, argparse._SubParsersAction):
                pending.extend(((*path, name), child)
                               for name, child in action.choices.items())


_SUBCOMMAND_GROUPS = [
    pytest.param(path, parser, id=" ".join(path))
    for path, parser in _registered_parsers()
    if hasattr(parser, "_subcommand_action")
]
_REQUIRED_COMMANDS = [
    group for group in _SUBCOMMAND_GROUPS
    if getattr(group.values[1], "_subcommand_required", False)
]
_REQUIRED_ARGUMENT_PARSERS = [
    pytest.param(path, parser, id=" ".join(path))
    for path, parser in _registered_parsers()
    if any(action.required and not isinstance(action, argparse._SubParsersAction)
           and (action.option_strings or action.nargs not in ("?", "*"))
           for action in parser._actions)
]


@pytest.fixture
def resource_free_cli(monkeypatch):
    forbidden = Mock(side_effect=AssertionError("syntax handling accessed project resources"))
    monkeypatch.setattr(cli.prefs, "get", forbidden)
    monkeypatch.setattr("tool.project_access.operation", forbidden)
    return forbidden


@pytest.mark.parametrize("path, command_parser", _REQUIRED_COMMANDS)
def test_missing_subcommand_matches_complete_help(path, command_parser, resource_free_cli,
                                                 monkeypatch, capsys):
    parser = cli.build_parser(read_preferences=False)
    with pytest.raises(SystemExit) as help_exit:
        parser.parse_args([*path, "-h"])
    assert help_exit.value.code == 0
    help_output = capsys.readouterr().out
    assert help_output == command_parser.format_help()

    monkeypatch.setattr(sys, "argv", ["crossing", *path])
    with pytest.raises(SystemExit) as missing_exit:
        cli.main()
    assert missing_exit.value.code == 2
    output = capsys.readouterr()
    assert not output.out
    assert output.err == f"✗ {command_parser.prog}: specify a subcommand.\n\n{help_output}"
    assert command_parser.prog == " ".join(("crossing", *path))
    assert command_parser._subcommand_action.dest not in output.err
    resource_free_cli.assert_not_called()


@pytest.mark.parametrize("help_flag", ["-h", "--help"])
@pytest.mark.parametrize("path, command_parser", _REQUIRED_COMMANDS)
def test_explicit_help_is_resource_free(path, command_parser, help_flag, resource_free_cli,
                                       monkeypatch, capsys):
    monkeypatch.setattr(sys, "argv", ["crossing", *path, help_flag])
    with pytest.raises(SystemExit) as result:
        cli.main()
    assert result.value.code == 0
    output = capsys.readouterr()
    assert output.out == command_parser.format_help()
    assert not output.err
    resource_free_cli.assert_not_called()


def test_root_command_displays_help_without_resources(resource_free_cli, monkeypatch, capsys):
    monkeypatch.setattr(sys, "argv", ["crossing"])
    cli.main()
    output = capsys.readouterr()
    assert output.out == cli.build_parser(read_preferences=False).format_help()
    assert not output.err
    resource_free_cli.assert_not_called()


@pytest.mark.parametrize("arguments, missing", [
    (["book", "new"], "slug"),
    (["tool", "model", "set"], "role, name"),
    (["shotlist", "show", "shot"], "index"),
])
def test_missing_arguments_remain_distinct(arguments, missing, resource_free_cli,
                                          monkeypatch, capsys):
    monkeypatch.setattr(sys, "argv", ["crossing", *arguments])
    with pytest.raises(SystemExit) as result:
        cli.main()
    assert result.value.code == 2
    error = capsys.readouterr().err
    assert "the following arguments are required:" in error
    assert missing in error
    assert "specify a subcommand" not in error
    assert "unknown subcommand" not in error
    resource_free_cli.assert_not_called()


@pytest.mark.parametrize("path, command_parser", _SUBCOMMAND_GROUPS)
def test_invalid_subcommands_match_contextual_help(path, command_parser, resource_free_cli,
                                                  monkeypatch, capsys):
    with pytest.raises(SystemExit) as help_exit:
        cli.build_parser(read_preferences=False).parse_args([*path, "-h"])
    assert help_exit.value.code == 0
    help_output = capsys.readouterr().out
    assert help_output == command_parser.format_help()

    monkeypatch.setattr(sys, "argv", ["crossing", *path, "not-a-command"])
    with pytest.raises(SystemExit) as result:
        cli.main()
    assert result.value.code == 2
    output = capsys.readouterr()
    assert not output.out
    assert output.err == (
        f"✗ {command_parser.prog}: unknown subcommand 'not-a-command'.\n\n{help_output}"
    )
    assert f"argument {command_parser._subcommand_action.dest}:" not in output.err
    resource_free_cli.assert_not_called()


@pytest.mark.parametrize("arguments, expected", [
    (["catalog", "list", "--media", "invalid-media"], "invalid choice:"),
    (["tool", "model", "get", "invalid-role"], "invalid choice:"),
    (["annotate", "shot", "--frames-per-shot", "not-an-integer"], "invalid int value:"),
])
def test_invalid_argument_values_remain_distinct(arguments, expected, resource_free_cli,
                                                monkeypatch, capsys):
    monkeypatch.setattr(sys, "argv", ["crossing", *arguments])
    with pytest.raises(SystemExit) as result:
        cli.main()
    assert result.value.code == 2
    error = capsys.readouterr().err
    assert expected in error
    assert "specify a subcommand" not in error
    assert "unknown subcommand" not in error
    resource_free_cli.assert_not_called()


@pytest.mark.parametrize("path, command_parser", _REQUIRED_ARGUMENT_PARSERS)
def test_required_arguments_match_contextual_help(path, command_parser, resource_free_cli,
                                                monkeypatch, capsys):
    with pytest.raises(SystemExit) as help_exit:
        cli.build_parser(read_preferences=False).parse_args([*path, "-h"])
    assert help_exit.value.code == 0
    help_output = capsys.readouterr().out
    monkeypatch.setattr(sys, "argv", ["crossing", *path])
    with pytest.raises(SystemExit) as result:
        cli.main()
    assert result.value.code == 2
    output = capsys.readouterr()
    assert not output.out
    header, contextual_help = output.err.split("\n\n", 1)
    assert header.startswith(f"✗ {command_parser.prog}: the following arguments are required:")
    assert contextual_help == help_output
    assert "_subcommand" not in header
    resource_free_cli.assert_not_called()


@pytest.mark.parametrize("entry_point", [True, False], ids=["main", "parser"])
@pytest.mark.parametrize("path, options, problem", [
    (["shotlist", "get"], [], "Must provide either --tmdb or filename."),
    (["shotlist", "get"], ["--tmdb"], "argument --tmdb: expected one argument."),
    (["shotlist", "get"], ["--tmdb", "bad"], "invalid int value:"),
    (["shotlist", "show", "shot"], ["0"], "Must provide either --tmdb or filename."),
    (["catalog", "list"], ["--media", "invalid"], "invalid choice:"),
    (["catalog", "list"], ["--bogus"], "unrecognized arguments: --bogus."),
    (["catalog", "list"], ["unexpected"], "unrecognized arguments: unexpected."),
    (["catalog", "set"], ["{"], "invalid JSON:"),
    (["catalog", "set"], ["[]"], "metadata must be a JSON object."),
    (["catalog", "set"], ['{"title":"Fixture","year":"1966"}'], "'year' must be an integer."),
    (["tool", "default", "set"], ["frames-per-shot", "bad"], "expected an integer."),
    (["tool", "default", "set"], ["min-frame-interval", "bad"], "expected a number."),
    (["media", "import"], ["--media", "movie"], "source (or use --pick)."),
    (["media", "import"], ["--media", "gameplay", "fixture.mp4"], "--game is required"),
    (["media", "channels"], [], "Provide either --all or a media type and query."),
    (["media", "channels"], ["--count", "movie"], "Provide either --all"),
    (["media", "normalize"], ["movie"], "Provide either --all"),
    (["media", "subtitle", "fetch"], [], "Provide a search query, --tmdb, or --all."),
    (["annotate", "shot"], ["fixture.mp4", "--manual", "caption"], "Provide shot index"),
    (["annotate", "shot"], ["--all", "--manual", "caption", "--resource-registry", "fixture.sqlite"],
     "Registered batch manual annotation"),
    (["annotate", "shot"], ["fixture.mp4", "--with-frame", "--resource-registry", "fixture.sqlite"],
     "Registered --with-frame"),
    (["annotate", "scene"], ["fixture.mp4", "1", "--log", "--resource-registry", "fixture.sqlite"],
     "Registered --with-frame"),
    (["search"], ["text"], "'search text' requires a query."),
    (["search"], ["vocabulary"], "'vocabulary' requires a field name"),
    (["search"], ["cooccurrence"], "requires --terms"),
    (["generate", "mosaic", "shots"], [], "specify --title TITLE or --all."),
    (["generate", "mosaic", "search"], ["text"], "text search requires a query phrase."),
    (["generate", "flipbook"], [], "specify --title, --tmdb, or --all."),
    (["generate", "film-title"], ["--all", "--set", "Fixture"], "with --set: specify --title."),
    (["index", "embed"], [], "Provide a title query or --tmdb"),
    (["index", "frame-embeddings", "audit"], [], "Provide a title query, --tmdb"),
    (["index", "palette", "create"], ["--all", "--visualize"], "--visualize requires --thumbnail."),
    (["index", "palette", "get"], ["--all", "--thumbnail", "--shot", "0"],
     "--shot applies only to best-frame palettes"),
    (["index", "palette", "manual"], ["--title", "Fixture", "--shot", "0",
                                    "--role", "figure", "--rgb", "256,0,0"], "--rgb must be three values"),
    (["index", "palette", "state"], [], "Must provide either --tmdb or --title."),
    (["index", "palette", "accept"], ["--title", "Fixture", "--choice", "1"],
     "specify --shot-id or --shot."),
    (["index", "silhouette", "extract"], ["horse", "--all-fields", "--all"],
     "not allowed with argument"),
    (["index", "silhouette", "extract"], ["horse"], "Specify a scope:"),
    (["index", "silhouette", "extract"], ["--fields", "objects", "--start-from-field", "animals", "--all"],
     "is not in the --fields list"),
    (["engraving", "smoke-test"], ["fixture.png", "--context", "{"], "Invalid --context JSON:"),
    (["sync", "frame-match"], [], "Provide --frame <path> or --vector-json <path>."),
])
def test_invocation_errors_match_exact_help(path, options, problem, entry_point,
                                          resource_free_cli, monkeypatch, capsys):
    parser = cli.build_parser(read_preferences=False)
    with pytest.raises(SystemExit) as help_exit:
        parser.parse_args([*path, "-h"])
    assert help_exit.value.code == 0
    help_output = capsys.readouterr().out
    monkeypatch.setattr(sys, "argv", ["crossing", *path, *options])
    with pytest.raises(SystemExit) as result:
        if entry_point:
            cli.main()
        else:
            parser.parse_args([*path, *options])
    assert result.value.code == 2
    output = capsys.readouterr()
    assert not output.out
    header, contextual_help = output.err.split("\n\n", 1)
    assert header.startswith(f"✗ crossing {' '.join(path)}: ")
    assert problem in header
    assert header.endswith(".")
    assert "_subcommand" not in header
    assert contextual_help == help_output
    resource_free_cli.assert_not_called()


@pytest.mark.parametrize("arguments, handler_name, expected", [
    (["search", "text", "--media", "movie", "horse"], "cmd_search", {"scope": ["horse"]}),
    (["shotlist", "get", "--tmdb", "0"], "cmd_shotlist", {"tmdb": 0}),
    (["media", "channels", "--count"], "cmd_media", {"count": True}),
    (["generate", "palette", "--visualizer"], "cmd_palette", {"visualizer": True}),
    (["sync", "frame-match", "--frame", "fixture.png", "--vector-json", "fixture.json"],
     "cmd_sync", {"frame": "fixture.png", "vector_json": "fixture.json"}),
])
def test_valid_conditional_arguments_dispatch(arguments, handler_name, expected, monkeypatch):
    monkeypatch.delenv("CROSSING_PROJECT", raising=False)
    monkeypatch.setattr(cli.prefs, "get", lambda key, default=None: default)
    handler = Mock()
    monkeypatch.setattr(cli, handler_name, handler)
    monkeypatch.setattr(sys, "argv", ["crossing", *arguments])
    cli.main()
    handler.assert_called_once()
    for name, value in expected.items():
        assert getattr(handler.call_args.args[0], name) == value


@pytest.mark.parametrize("exception_type", [ValueError, FileNotFoundError])
def test_shotlist_get_operational_errors_do_not_show_help(exception_type, monkeypatch,
                                                        tmp_path, capsys):
    monkeypatch.setattr(cli, "_require_path", Mock())
    monkeypatch.setattr(cli.prefs, "get", lambda key, default=None: str(tmp_path) if key == "path" else default)
    monkeypatch.setattr("data.shotlist.resolve_filename",
                        Mock(side_effect=exception_type("fixture resource unavailable")))
    args = cli.build_parser(read_preferences=False).parse_args(["shotlist", "get", "fixture.mp4"])
    with pytest.raises(SystemExit) as result:
        args.func(args)
    assert result.value.code == 1
    output = capsys.readouterr()
    assert output.err == "✗ Error: fixture resource unavailable\n"
    assert "usage:" not in output.err


def test_unexpected_validation_exception_is_not_reinterpreted(monkeypatch):
    monkeypatch.setattr("data.metadata.validate_metadata",
                        Mock(side_effect=RuntimeError("unexpected failure")))
    with pytest.raises(RuntimeError, match="unexpected failure"):
        cli.build_parser(read_preferences=False).parse_args(
            ["catalog", "set", '{"title":"Fixture","year":1966}'])


def test_tool_size_reports_parent_help_without_relocating_command(resource_free_cli,
                                                                monkeypatch, capsys):
    parser = cli.build_parser(read_preferences=False)
    with pytest.raises(SystemExit) as help_exit:
        parser.parse_args(["tool", "-h"])
    assert help_exit.value.code == 0
    help_output = capsys.readouterr().out
    monkeypatch.setattr(sys, "argv", ["crossing", "tool", "size"])
    with pytest.raises(SystemExit) as error:
        cli.main()
    assert error.value.code == 2
    assert capsys.readouterr().err == (
        f"✗ crossing tool: unknown subcommand 'size'.\n\n{help_output}"
    )
    handler = Mock()
    monkeypatch.setattr(cli, "cmd_model", handler)
    args = parser.parse_args(["tool", "model", "size", "fixture-model"])
    args.func(args)
    handler.assert_called_once_with(args)
    assert args.model_subcommand == "size"
    assert args.model == "fixture-model"
    resource_free_cli.assert_not_called()


def test_bare_tool_model_displays_configured_models(monkeypatch, capsys):
    monkeypatch.setattr(cli.prefs, "get", lambda key, default=None: f"configured-{key}")
    args = cli.build_parser(read_preferences=False).parse_args(["tool", "model"])
    args.func(args)
    assert capsys.readouterr().out == "".join(
        f"{role}: configured-{key}\n" for role, key in cli._MODEL_KEYS.items()
    )


@pytest.mark.parametrize("arguments, handler_name, expected", [
    (["visualizer"], "cmd_visualizer", {"visualizer_subcommand": None}),
    (["backup"], "cmd_backup", {"backup_subcommand": None}),
    (["tool", "model"], "cmd_tool", {"model_subcommand": None}),
    (["tool", "default"], "cmd_tool", {"default_subcommand": None}),
    (["index", "frame-embeddings", "--all"], "cmd_index", {"frame_embeddings_action": None}),
    (["shotlist", "--visualizer"], "cmd_shotlist", {"visualizer": True}),
    (["generate", "mosaic", "--visualizer"], "cmd_mosaic", {"visualizer": True}),
    (["generate", "cloud", "--visualizer"], "cmd_cloud", {"visualizer": True}),
    (["generate", "flipbook", "--visualizer"], "cmd_flipbook", {"visualizer": True}),
    (["catalog", "list", "--media", "gameplay"], "cmd_catalog",
     {"catalog_subcommand": "list", "media": "gameplay"}),
    (["annotate", "shot", "fixture.mp4"], "_shotlist_annotate",
     {"model": "configured-model", "frames_per_shot": 7}),
    (["annotate", "shot", "fixture.mp4", "--model", "explicit-model", "--frames-per-shot", "3"],
     "_shotlist_annotate", {"model": "explicit-model", "frames_per_shot": 3}),
])
def test_main_preserves_defaults_shortcuts_and_valid_dispatch(arguments, handler_name, expected,
                                                            monkeypatch):
    monkeypatch.delenv("CROSSING_PROJECT", raising=False)
    configured = {
        cli._MODEL_KEYS["annotate"]: "configured-model",
        cli._ANNOTATE_DEFAULT_KEYS["frames-per-shot"][0]: 7,
    }
    monkeypatch.setattr(cli.prefs, "get", lambda key, default=None: configured.get(key, default))
    handler = Mock()
    monkeypatch.setattr(cli, handler_name, handler)
    monkeypatch.setattr(sys, "argv", ["crossing", *arguments])
    cli.main()
    handler.assert_called_once()
    args = handler.call_args.args[0]
    for key, value in expected.items():
        assert getattr(args, key) == value


def test_bare_visualizer_dispatches_to_project(monkeypatch):
    project = Mock()
    monkeypatch.setattr(cli, "_project_visualizer", project)
    args = cli.build_parser(read_preferences=False).parse_args(["visualizer"])
    args.func(args)
    project.assert_called_once_with(args)


def test_top_level_help_lists_commands_alphabetically(capsys):
    commands = [
        "annotate", "backup", "book", "catalog", "engraving", "generate", "index",
        "media", "search", "shotlist", "silhouette", "subtitles",
        "sync", "tool", "visualizer",
    ]
    parser = cli.build_parser()

    with pytest.raises(SystemExit) as result:
        parser.parse_args(["-h"])

    assert result.value.code == 0
    help_text = capsys.readouterr().out
    assert "{" + ",".join(commands) + "}" in parser.format_usage()
    assert re.findall(r"^    (\w+)\s", help_text, re.MULTILINE) == commands


def test_all_subcommand_help_lists_commands_alphabetically():
    pending = [cli.build_parser()]

    while pending:
        parser = pending.pop()
        if parser.epilog and parser.epilog.startswith("Subcommands:\n"):
            summary = parser.epilog.split("\n\n", 1)[0]
            summary_commands = re.findall(r"^  (\S+)\s", summary, re.MULTILINE)
            assert summary_commands == sorted(summary_commands), parser.prog
        for action in parser._actions:
            if not isinstance(action, argparse._SubParsersAction):
                continue
            commands = sorted(action.choices)
            assert "{" + ",".join(commands) + "}" in parser.format_usage(), parser.prog
            listed_commands = [
                name for name in re.findall(r"^    (\S+)\s", parser.format_help(), re.MULTILINE)
                if name in action.choices
            ]
            assert listed_commands == commands, parser.prog
            pending.extend(action.choices.values())




def test_catalog_visualizer_command_dispatch(monkeypatch):
    from unittest.mock import Mock

    launch = Mock()
    monkeypatch.setattr(cli, "_require_path", Mock())
    monkeypatch.setattr(cli, "_require_visualizer_deps", Mock())
    monkeypatch.setattr(cli.prefs, "get", lambda key, default=None: "/fixture-project")
    monkeypatch.setattr("visualizers.catalog_visualizer.run_visualizer", launch)
    args = cli.build_parser().parse_args(["visualizer", "catalog"])
    args.func(args)
    launch.assert_called_once_with("/fixture-project")


@pytest.mark.parametrize("arguments", [["metadata", "list"], ["visualizer", "metadata"]])
def test_obsolete_metadata_commands_are_rejected(arguments):
    with pytest.raises(SystemExit) as error:
        cli.build_parser().parse_args(arguments)
    assert error.value.code == 2


@pytest.mark.parametrize("subcommand, options, expected", [
    ("get", ["Django", "--tmdb", "123", "--media", "gameplay", "--markdown", "--open"],
     {"query": "Django", "tmdb": 123, "media": "gameplay", "markdown": True, "open": True}),
    ("set", ['{"title":"Django","year":1966}', "--approved-resource-edit"],
     {"json_data": '{"title":"Django","year":1966}', "approved_resource_edit": True}),
    ("update", ["--file", "film.mp4", "--media", "movie", "--force"],
     {"file": "film.mp4", "media": "movie", "force": True}),
    ("count", ["--media", "gameplay"], {"media": "gameplay"}),
    ("list", ["--year", "1966", "--director", "Corbucci", "--fields", "title,year",
              "--sort", "year", "--reverse", "--media", "movie"],
     {"year": "1966", "director": "Corbucci", "fields": "title,year",
      "sort": "year", "reverse": True, "media": "movie"}),
    ("prune", ["--media", "gameplay", "--confirm"], {"media": "gameplay", "confirm": True}),
    ("audit", ["--media", "movie"], {"media": "movie"}),
    ("stats", ["--media", "gameplay", "--json"], {"media": "gameplay", "json": True}),
])
def test_catalog_subcommand_arguments_and_dispatch(monkeypatch, subcommand, options, expected):
    from unittest.mock import Mock

    handler = Mock()
    monkeypatch.setattr(cli, "_require_path", Mock())
    monkeypatch.setattr(cli, "_catalog_" + subcommand, handler)
    args = cli.build_parser().parse_args(["catalog", subcommand, *options])
    assert args.func is cli.cmd_catalog
    assert args.catalog_subcommand == subcommand
    for name, value in expected.items():
        assert getattr(args, name) == value
    args.func(args)
    handler.assert_called_once_with(args)


def test_catalog_registry_option_preserved():
    args = cli.build_parser().parse_args([
        "catalog", "--resource-registry", "registry.sqlite3", "set", '{"title":"Fixture","year":1966}',
        "--approved-resource-edit",
    ])
    assert args.resource_registry == "registry.sqlite3"
    assert args.approved_resource_edit