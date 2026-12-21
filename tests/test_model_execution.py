import asyncio
import sys
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest
from langchain_core.messages import AIMessage, SystemMessage
from core.llm import factory


@pytest.fixture
def model(monkeypatch):
    monkeypatch.setattr(factory, "start_call", Mock(return_value="event"))
    monkeypatch.setattr(factory, "finish_call", Mock())
    return factory.LoggedChatModel(Mock(), "ideate", context="role", strict_scientific=True)


def test_strict_repair_preserves_string_prompt(model):
    good = AIMessage(content=[{"type": "text", "text": "[]"}])
    bad = AIMessage(content="invalid")
    model.inner.invoke.side_effect = [bad, good, bad, bad]
    assert model.invoke("original").content == "[]"
    assert [m.content for m in model.inner.invoke.call_args.args[0][:-1]] == ["role", "original"]
    with pytest.raises(ValueError):
        model.invoke([SystemMessage(content=["rules"])])
    assert model.inner.invoke.call_args.args[0][0].content == ["rules", "role"]


def test_async_and_stream_usage(model):
    async def chunks():
        yield "a"
        yield "b"

    async def run():
        model.inner.ainvoke = AsyncMock(side_effect=["ok", asyncio.CancelledError, RuntimeError])
        assert await model.ainvoke("x") == "ok"
        for error, status in [(asyncio.CancelledError, "interrupted"), (RuntimeError, "failed")]:
            with pytest.raises(error):
                await model.ainvoke("x")
            factory.finish_call.assert_called_with("event", None, status)
        model.inner.astream.return_value = chunks()
        assert [v async for v in model.astream("x")] == ["a", "b"]
        factory.finish_call.assert_called_with("event", "ab", "succeeded")

    asyncio.run(run())
    model.inner.stream.return_value = ["a", "b"]
    stream = model.stream("x")
    assert next(stream) == "a"
    stream.close()
    factory.finish_call.assert_called_with("event", "a", "interrupted")
    assert list(model.stream("x")) == ["a", "b"]
    factory.finish_call.assert_called_with("event", "ab", "succeeded")


def test_provider_and_step_precedence(model, monkeypatch):
    cfg = SimpleNamespace(llm_provider="anthropic", llm_model=None, anthropic_api_key="", openai_api_key="")
    monkeypatch.setattr(factory, "get_config", lambda: cfg)
    for provider in ("anthropic", "openai"):
        monkeypatch.setitem(sys.modules, "langchain_" + provider, Mock())
    llm = dict(
        default_model=dict(provider="anthropic", model="base"),
        default_max_output_tokens="512",
        step_overrides=dict(
            ideate=dict(provider="openai", model="special", max_output_tokens="900"), evaluate="second"
        ),
        timeout=30,
    )
    profile = dict(llm=llm, scientific_research=True)
    assert factory.get_llm("evaluate", profile).model_name == "second"
    assert factory.get_llm("research", profile).output_limit == 512
    chosen = factory.get_llm("ideate", profile)
    assert chosen.strict_scientific and chosen.output_limit == 900
    sys.modules["langchain_openai"].ChatOpenAI.assert_called_once_with(
        model="special", api_key="", max_tokens=900, timeout=30
    )
    assert factory.get_llm("ideate", profile, "anthropic", "explicit").model_name == "explicit"
    with pytest.raises(ValueError, match="provider"):
        factory.get_llm(provider="unknown")
