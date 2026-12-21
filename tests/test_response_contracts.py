import importlib.util
import json
import os
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from configs import config
from core.llm import structured
from core.utils import utils


@pytest.fixture
def legacy():
    spec = importlib.util.spec_from_file_location(
        "legacy_utils", Path(utils.__file__).parents[1] / "utils.py"
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_nested_responses_and_truncation(legacy):
    item = {"quoted": '}"[', "nested": {"list": [2]}}
    raw = json.dumps(item)
    for parser in (legacy, utils):
        assert parser.extract_json_object("noise {bad} " + raw + " end") == item
        assert parser.extract_json_array("note [bad] [" + raw + "]") == [item]
        assert parser.extract_json_array("[" + raw + ', {"cut":') == [item]
        for bad in ("none", "[invalid]", "[", "[{bad}", "[{"):
            with pytest.raises(ValueError):
                parser.extract_json_array(bad)
        for bad in ("none", "{", "{bad}"):
            with pytest.raises(ValueError):
                parser.extract_json_object(bad)


def test_display_and_sections(legacy, tmp_path):
    path = tmp_path / "example.yaml"
    assert utils.load_yaml_section("sub", path) == {}
    path.write_text("sub: [")
    assert utils.load_yaml_section("sub", path) == {}
    path.write_text("sub: {key: 3}")
    assert utils.load_yaml_section("sub", path) == legacy.load_yaml_section(path, "sub") == {"key": 3}
    assert [utils.fmt_value(x) for x in ("ab", [], {}, 1)] == ["2 chars", "0 items", "0 keys", "1"]
    assert [legacy.fmt_value(x) for x in (1.23456, [1], 2)] == ["1.235", "[1]", "2"]


def test_config_precedence_and_paths(tmp_path, monkeypatch):
    env = tmp_path / ".env"
    cfg = tmp_path / "config.yaml"
    monkeypatch.setattr(os, "environ", dict(os.environ, FIRST="existing"))
    for key in ("SECOND", "OTHER"):
        os.environ.pop(key, None)
    monkeypatch.setattr(config, "runtime_path", Path)
    monkeypatch.setattr(config, "_ENV_PATH", env)
    monkeypatch.setattr(config, "_CONFIG_PATH", cfg)
    monkeypatch.setattr(config, "get_config", config.get_config.__wrapped__)
    env.write_text('# note\nbad\nFIRST=new\nSECOND="abc # d" # ignored\n')
    cfg.write_text(
        f"dev_root: {tmp_path.as_posix()}\n"
        + 'chroma_ssl: "yes"\nchroma_port: "8000"\nvalues: ["${FIRST}", "${SECOND}", "${OTHER:fallback}", 1]\n'
        "cache_locations: {one: {default: dev/a}, two: {}}"
    )
    data = config.get_config()
    assert data.values == ["existing", "abc # d", "fallback", 1]
    assert data.chroma_ssl is True and data.chroma_port == 8000
    assert config.cache_path("one") == tmp_path / "a"
    for key in ("two", "missing"):
        with pytest.raises(KeyError):
            config.cache_path(key)
    assert config.resolve_dev_path("") == tmp_path
    assert config.resolve_dev_path(cfg) == cfg
    assert config.resolve_dev_path("a") == Path("a")
    cfg.write_text("ray_mode: invalid")
    with pytest.raises(ValueError, match="ray_mode"):
        config.get_config()


def test_proposal_repair_and_bound():
    item = dict(name="A", description="d", hypothesis="h", hyperparameters={}, success_criterion="s")
    bad = SimpleNamespace(content=json.dumps([item, dict(item, name=" a ")]))
    good = SimpleNamespace(content="\x60\x60\x60json\n" + json.dumps([item]) + "\n\x60\x60\x60")
    llm = Mock()
    llm.invoke.side_effect = [bad, good, bad, bad]
    assert structured.invoke_proposals(llm, ["start"]) == [item]
    assert "Invalid response" in llm.invoke.call_args.args[0][-1].content
    with pytest.raises(ValueError, match="uniquely"):
        structured.invoke_proposals(llm, [])
    assert llm.invoke.call_count == 4
    for meta in (dict(stop_reason="max_tokens"), dict(finish_reason="length")):
        good.response_metadata = meta
        with pytest.raises(ValueError, match="truncated"):
            structured.strict_json(good, list[structured.Proposal])
