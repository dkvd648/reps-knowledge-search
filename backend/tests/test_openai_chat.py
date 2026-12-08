import pytest
from langchain_core.messages import AIMessage, HumanMessage, SystemMessage

from app.config import Settings
from app.llm import build_chat
from app.openai_chat import OpenAIResponsesChat, _prompt_to_messages, _strict_schema, _to_input


def test_defaults_are_gpt_sol_low():
    settings = Settings(_env_file=None)
    assert settings.llm_provider == "openai"
    assert settings.openai_model == "gpt-6.2-sol"
    assert settings.openai_reasoning_effort == "low"


def test_provider_must_be_known():
    with pytest.raises(ValueError):
        Settings(_env_file=None, llm_provider="other")


def test_llm_ready_follows_provider():
    assert not Settings(_env_file=None).llm_ready()
    assert Settings(_env_file=None, openai_api_key="x").llm_ready()
    assert not Settings(_env_file=None, llm_provider="gemini", openai_api_key="x").llm_ready()
    assert Settings(_env_file=None, llm_provider="gemini", gemini_api_key="x").llm_ready()


def test_build_chat_openai_uses_settings():
    settings = Settings(_env_file=None, openai_api_key="test-key")
    chat = build_chat(settings)
    assert isinstance(chat, OpenAIResponsesChat)
    assert chat.model == "gpt-6.2-sol"
    assert chat.reasoning_effort == "low"
    params = chat._params([HumanMessage(content="hi")])
    assert params["reasoning"] == {"effort": "low"}
    assert params["store"] is False


def test_build_chat_gemini_path_still_works():
    from langchain_google_genai import ChatGoogleGenerativeAI

    settings = Settings(_env_file=None, llm_provider="gemini", gemini_api_key="test-key")
    chat = build_chat(settings)
    assert isinstance(chat, ChatGoogleGenerativeAI)
    assert chat.model.endswith("gemini-3.8-flash")


def test_strict_schema_closes_every_object():
    schema = {
        "type": "object",
        "properties": {"a": {"type": "object", "properties": {"b": {"type": "integer"}}}, "c": {"type": "array", "items": {"type": "string"}}},
        "required": ["a"],
    }
    strict = _strict_schema(schema)
    assert strict["additionalProperties"] is False
    assert strict["properties"]["a"]["additionalProperties"] is False
    assert "additionalProperties" not in schema


def test_messages_map_to_roles():
    items = _to_input([SystemMessage(content="s"), HumanMessage(content="h"), AIMessage(content="a")])
    assert [item["role"] for item in items] == ["system", "user", "assistant"]


def test_prompt_inputs_are_normalized():
    assert _prompt_to_messages("question")[0].content == "question"
    pairs = _prompt_to_messages([("system", "s"), ("human", "h")])
    assert [message.type for message in pairs] == ["system", "human"]
