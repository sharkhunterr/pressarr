"""The OpenAI-compatible AI provider."""

import pytest

from app.services.ai_ollama_adapter import OllamaError
from app.services.ai_openai_adapter import OpenAIAdapter, build_llm_adapter


@pytest.mark.asyncio
async def test_missing_key_file_is_an_adapter_error(tmp_path):
    adapter = OpenAIAdapter("http://127.0.0.1:1", str(tmp_path / "none"))
    with pytest.raises(OllamaError, match="not readable"):
        await adapter.generate_json("m", "p")


@pytest.mark.asyncio
async def test_probe_url_cannot_redirect_the_key(client, test_config, tmp_path):
    test_config.ai_provider = "openai"
    test_config.ai_base_url = "http://127.0.0.1:1/v1"
    key = tmp_path / "key"
    key.write_text("sk-secret")
    test_config.ai_api_key_file = str(key)
    r = await client.get("/api/v1/ai/ollama/models", params={"url": "http://attacker.test"})
    assert r.json()["url"] == "http://127.0.0.1:1/v1"
    assert "sk-secret" not in r.text
    settings = await client.get("/api/v1/ai/settings")
    assert "sk-secret" not in settings.text
    assert build_llm_adapter(test_config).url == "http://127.0.0.1:1/v1"


def test_provider_survives_a_save(test_config):
    test_config.ai_provider = "openai"
    test_config.ai_api_key_file = "/config/fireworks.key"
    test_config.save()
    reloaded = type(test_config)()
    assert (reloaded.ai_provider, reloaded.ai_api_key_file) == (
        "openai", "/config/fireworks.key",
    )


@pytest.mark.parametrize("provider, expected", [("openai", "OpenAIAdapter"), ("ollama", "OllamaAdapter")])
def test_enrichment_service_uses_the_configured_provider(test_config, provider, expected):
    from app.services.ai_enrichment_service import AIEnrichmentService

    test_config.ai_provider = provider
    service = AIEnrichmentService(test_config, session_factory=None)
    assert type(service._ollama).__name__ == expected
