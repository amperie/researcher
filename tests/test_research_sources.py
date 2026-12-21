import io
from datetime import datetime
from types import SimpleNamespace as NS
from unittest.mock import Mock
import anthropic
import pytest
import tiktoken

from core.tools import arxiv_tool as papers, research_tools as tools, research_tool_catalog as catalog
from core.llm.context import build_context, role_context


@pytest.fixture
def cache(monkeypatch, tmp_path):
    monkeypatch.setattr(papers, "_SEARCH_CACHE_DIR", tmp_path)
    monkeypatch.setattr(papers, "_PAPERS_CACHE_DIR", tmp_path)
    monkeypatch.setattr(tools, "_WEB_CACHE_DIR", tmp_path)
    client = Mock()
    monkeypatch.setattr(papers.arxiv, "Client", lambda **kw: client)
    return client


def test_query_and_cache(cache, monkeypatch):
    paper = NS(
        title="Study",
        summary="a\nb",
        entry_id="https://example.org",
        published=datetime(2024, 1, 1),
        categories=["cs.AI"],
        get_short_id=lambda: "2401.00001",
    )
    cache.results.return_value = [paper]
    llm = Mock()
    llm.invoke.return_value.content = '["mean AND variance","mean variance","model alignment"]'
    monkeypatch.setattr(tools, "get_llm", lambda *_: llm)
    cfg = dict(llm_query_rewrite=True, categories=["cs.AI"], match_any=True)
    for _ in range(2):
        rows = tools.collect_arxiv("A long question", {}, cfg, {})
        assert len(rows) == 1 and rows[0]["summary"] == "a b"
    assert cache.results.call_count == 2
    assert tools._build_arxiv_query("x", "", {"query": "test"}) == "test"
    assert tools._build_arxiv_query("x", "", {"query_terms": ["word"]}) == "word"
    assert len(tools._build_arxiv_query("experiment " * 100, "machine learning", {})) < 200
    assert tools._normalize_llm_queries("- model\n* training", max_queries=1) == ["model"]
    cache.results.side_effect = TimeoutError()
    for _ in range(2):
        assert papers.search_arxiv("unavailable", 3) == []
    assert cache.results.call_count == 3


def test_reading(cache, monkeypatch):
    key = "2401.00001"
    assert not papers.load_cached_digest(key)
    papers.save_digest(key, {"digest": "abc"})
    assert papers.load_cached_digest(key)["digest"] == "abc"
    html = b"<article><script>hidden</script><p>" + b"example " * 300 + b"</p></article>"
    fetch = Mock(side_effect=[io.BytesIO(html)])
    monkeypatch.setattr(papers.urllib.request, "urlopen", fetch)
    for _ in range(2):
        text = papers.download_paper_text(key)
        assert "example" in text and "hidden" not in text
    assert fetch.call_count == 1 and not papers.download_paper_text("bad")


def test_domain_search(cache, monkeypatch):
    html = '<a class="result__a" href="https://example.org/test"> Example </a><div class="result__snippet"> Result </div>'
    fetch = Mock(return_value=html)
    monkeypatch.setattr(tools, "_fetch_text", fetch)
    for _ in range(2):
        results = tools._collect_domain_search_artifacts(
            direction="test",
            tool_cfg={},
            source_name="search",
            source_type="web",
            domains=["example.org"],
            title="Search",
            extra_query_terms=["terms"],
        )
        assert results[0]["title"] == "Example" and results[0]["summary"] == "Result"
    fetch.assert_called_once()


def test_web_citations(monkeypatch):
    llm = Mock()
    llm.invoke.return_value.content = '["compact query example"]'
    monkeypatch.setattr(tools, "get_llm", lambda *_: llm)
    client = Mock()
    monkeypatch.setattr(anthropic, "Anthropic", lambda **kwargs: client)
    citation = NS(type="web_search_result_location", title="a", url="https://example.org")
    client.messages.create.side_effect = [
        NS(content=[]),
        NS(content=[NS(type="text", text="fact", citations=[citation] * 2)]),
    ]
    config = dict(max_uses=2, name="web", model="test", max_results=3)
    rows = tools.collect_web_sources("test " * 100, {}, config, {})
    assert len(rows) == 1 and rows[0]["url"] == citation.url
    assert (
        client.messages.create.call_args_list[0].kwargs["messages"][0]["content"] == "compact query example"
    )


def test_catalog_and_context(tmp_path, monkeypatch, minimal_profile):
    monkeypatch.setattr(catalog, "RESEARCH_TOOL_CATALOG_DIR", tmp_path)
    path = "core.tools.research_tools.collect_profile_context"
    (tmp_path / "tools.yaml").write_text("tools:\n  profile:\n    tool: " + path + "\n    params: {a: 1}")
    refs = catalog.resolve_research_tool_refs([path, dict(ref="profile", params={"b": 2})], path_key="tool")
    assert refs[1]["params"] == {"a": 1, "b": 2}
    assert tools.load_research_tool(path)("question", minimal_profile, {}, {})
    with pytest.raises(catalog.ResearchToolCatalogError):
        catalog.resolve_research_tool_refs([{"ref": "missing"}], path_key="tool")
    adapter = Mock()
    adapter.validate_environment.return_value = {"available": True}
    adapter.build_context.return_value = {"test": 1}
    monkeypatch.setattr(tools, "load_adapter", lambda _: adapter)
    assert len(tools.collect_adapter_context("q", minimal_profile, {}, {})) == 2
    adapter.memory_record_to_artifact.return_value = {"title": "record"}
    memory = Mock()
    memory.search.return_value = [{"record": {}, "distance": 0.2}]
    monkeypatch.setattr(tools.MemoryService, "for_profile", lambda _: memory)
    assert tools.collect_prior_experiments("q", minimal_profile, {}, {})[0]["metadata"]["distance"] == 0.2


def test_role_budget(monkeypatch, tmp_path):
    monkeypatch.setattr(tiktoken, "get_encoding", lambda _: NS(encode_ordinary=str.split))
    packages = tmp_path / "contexts"
    packages.mkdir()
    (packages / "base.yaml").write_text("sources: [{type: inline, content: common}]")
    folder = tmp_path / "profiles"
    folder.mkdir()
    (folder / "guide.md").write_text("guidance")
    (folder / "skip.md").write_text("secret")
    config = dict(
        inherit=["base", "base"],
        max_tokens=100,
        sources=[
            dict(type="directory", path=".", exclude=["skip.md"], roles=["director"]),
            dict(type="file", path="guide.md", roles=["review"]),
            dict(type="inline", content="optional " * 200, mode="optional"),
        ],
    )
    prompts = build_context(config, folder / "profile.yaml")
    assert "guidance" in prompts["director"] and "secret" not in prompts["director"]
    assert "guidance" in prompts["review"] and "optional" not in prompts["review"]
    assert "guidance" not in role_context({"_role_context": prompts}, "other")
    for bad in [dict(max_tokens=1), dict(sources=[{}]), dict(inherit=["../bad"]), dict(sources="bad")]:
        with pytest.raises(ValueError):
            build_context({**config, **bad}, folder / "profile.yaml")
    (packages / "base.yaml").write_text("inherit: [base]")
    with pytest.raises(ValueError, match="Circular"):
        build_context(config, folder / "p.yaml")
