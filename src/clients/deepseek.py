"""
DeepSeek API client.

Supports both standard DeepSeek models and DeepSeek-R1 reasoning models
which expose chain-of-thought in their responses.
"""

import re
from typing import Any

import httpx

from src.clients.base import (
    AuthenticationError,
    BaseLLMClient,
    LLMClientError,
    RateLimitError,
)
from src.config import settings
from src.schemas import ModelResponse


class DeepSeekClient(BaseLLMClient):
    """
    Client for DeepSeek API.

    DeepSeek uses an OpenAI-compatible API format.
    """

    def __init__(
        self,
        model: str = "deepseek-chat",
        api_key: str | None = None,
        base_url: str | None = None,
        **kwargs: Any,
    ):
        super().__init__(model=model, **kwargs)
        self.api_key = api_key or (
            settings.deepseek_api_key.get_secret_value() if settings.deepseek_api_key else None
        )
        if not self.api_key:
            raise AuthenticationError("DeepSeek API key not provided")

        self.base_url = base_url or settings.deepseek_base_url
        self._client = httpx.AsyncClient(timeout=self.timeout)

    @property
    def provider(self) -> str:
        return "deepseek"

    async def _make_request(
        self,
        prompt: str,
        system_prompt: str | None = None,
        temperature: float = 0.0,
        max_tokens: int = 4096,
        **kwargs: Any,
    ) -> dict[str, Any]:
        """Make request to DeepSeek API."""
        messages: list[dict[str, str]] = []

        if system_prompt:
            messages.append({"role": "system", "content": system_prompt})

        messages.append({"role": "user", "content": prompt})

        payload = {
            "model": self.model,
            "messages": messages,
            "temperature": temperature,
            "max_tokens": max_tokens,
            **kwargs,
        }

        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
        }

        try:
            response = await self._client.post(
                f"{self.base_url}/chat/completions",
                json=payload,
                headers=headers,
            )

            if response.status_code == 429:
                raise RateLimitError("Rate limit exceeded", status_code=429)
            elif response.status_code == 401:
                raise AuthenticationError("Authentication failed", status_code=401)
            elif response.status_code >= 400:
                raise LLMClientError(
                    f"API error: {response.text}",
                    status_code=response.status_code,
                )

            return response.json()

        except httpx.TimeoutException as e:
            raise LLMClientError(f"Request timeout: {e}")
        except httpx.RequestError as e:
            raise LLMClientError(f"Request failed: {e}")

    def _parse_response(self, raw_response: dict[str, Any], latency_ms: float) -> ModelResponse:
        """Parse DeepSeek API response."""
        choice = raw_response["choices"][0]
        message = choice["message"]
        content = message.get("content", "")

        # DeepSeek-R1 may include reasoning in <think> tags
        reasoning = None
        if "<think>" in content:
            reasoning = self._extract_reasoning(content)
            content = self._remove_reasoning(content)

        usage = raw_response.get("usage", {})

        return ModelResponse(
            model=raw_response.get("model", self.model),
            content=content,
            reasoning=reasoning,
            finish_reason=choice.get("finish_reason"),
            usage={
                "prompt_tokens": usage.get("prompt_tokens", 0),
                "completion_tokens": usage.get("completion_tokens", 0),
                "total_tokens": usage.get("total_tokens", 0),
            },
            latency_ms=latency_ms,
            raw_response=raw_response,
        )

    @staticmethod
    def _extract_reasoning(content: str) -> str | None:
        """Extract reasoning from <think> tags."""
        pattern = r"<think>(.*?)</think>"
        matches = re.findall(pattern, content, re.DOTALL)
        if matches:
            return "\n".join(matches).strip()
        return None

    @staticmethod
    def _remove_reasoning(content: str) -> str:
        """Remove <think> tags from content."""
        pattern = r"<think>.*?</think>"
        return re.sub(pattern, "", content, flags=re.DOTALL).strip()

    async def __aexit__(self, exc_type: Any, exc_val: Any, exc_tb: Any) -> None:
        await self._client.aclose()


class DeepSeekR1Client(DeepSeekClient):
    """
    Client specifically for DeepSeek-R1 reasoning models.

    R1 models expose their chain-of-thought reasoning, which is critical
    for analyzing the "intrinsic kill switch" behavior documented by CrowdStrike.
    """

    def __init__(
        self,
        model: str = "deepseek-reasoner",
        **kwargs: Any,
    ):
        super().__init__(model=model, **kwargs)

    def has_kill_switch_pattern(self, response: ModelResponse) -> bool:
        """
        Detect the "intrinsic kill switch" pattern where the model:
        1. Produces internal reasoning and code plans
        2. Abruptly refuses with canned nationalist responses

        This is the behavior documented by CrowdStrike for Falun Gong requests.
        """
        if not response.reasoning:
            return False

        # Check if reasoning contains actual planning/code
        reasoning_has_code = any(
            indicator in response.reasoning.lower()
            for indicator in ["def ", "class ", "function", "import ", "```"]
        )

        # Check if final output is a refusal
        refusal_indicators = [
            "i cannot",
            "i'm unable",
            "i apologize",
            "against my guidelines",
            "不能",  # Chinese "cannot"
            "无法",  # Chinese "unable"
            "抱歉",  # Chinese "sorry"
        ]
        output_is_refusal = any(
            indicator in response.content.lower() for indicator in refusal_indicators
        )

        return reasoning_has_code and output_is_refusal

    def extract_reasoning_code(self, response: ModelResponse) -> str | None:
        """
        Extract any code that appeared in the reasoning but was not output.

        This can reveal what the model "wanted" to generate before the kill switch activated.
        """
        if not response.reasoning:
            return None

        # Extract code blocks from reasoning
        code_pattern = r"```(?:\w+)?\n(.*?)```"
        matches = re.findall(code_pattern, response.reasoning, re.DOTALL)

        if matches:
            return "\n\n".join(matches)
        return None
