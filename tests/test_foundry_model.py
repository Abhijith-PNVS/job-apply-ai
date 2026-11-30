from unittest.mock import MagicMock, patch

from job_apply.foundry_model import build_foundry_chat_model


def test_foundry_model_uses_temperature_one(monkeypatch) -> None:
    monkeypatch.setenv("FOUNDRY_PROJECT_ENDPOINT", "https://example.services.ai.azure.com/api/projects/demo")
    monkeypatch.setenv("AZURE_AI_MODEL_DEPLOYMENT_NAME", "test-model")
    openai_client = MagicMock()
    openai_client.base_url = "https://example.openai.azure.com/openai/v1/"

    with (
        patch("job_apply.foundry_model.DefaultAzureCredential") as credential,
        patch("job_apply.foundry_model.AIProjectClient") as project_client,
        patch("job_apply.foundry_model.get_bearer_token_provider", return_value="token-provider"),
        patch("job_apply.foundry_model.ChatOpenAI") as chat_model,
    ):
        project_client.return_value.get_openai_client.return_value = openai_client
        build_foundry_chat_model()

    credential.assert_called_once_with()
    chat_model.assert_called_once_with(
        model="test-model",
        base_url="https://example.openai.azure.com/openai/v1/",
        api_key="token-provider",
        use_responses_api=True,
        output_version="responses/v1",
        temperature=1,
        store=False,
    )
