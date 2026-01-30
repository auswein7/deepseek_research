"""
Local model client for HuggingFace models served via vLLM or TGI.

Supports OpenAI-compatible endpoints from vLLM, text-generation-inference,
or any other server exposing the OpenAI chat completions API.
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


class LocalLLMClient(BaseLLMClient):
    """
    Client for locally-served LLMs via OpenAI-compatible API.
    
    Works with:
    - vLLM (recommended for DeepSeek models)
    - text-generation-inference (TGI)
    - LocalAI
    - Ollama (with OpenAI compatibility layer)
    - Any OpenAI-compatible server
    """

    def __init__(
        self,
        model: str,
        base_url: str = "http://localhost:8000/v1",
        api_key: str = "not-needed",  # Most local servers don't require auth
        **kwargs: Any,
    ):
        super().__init__(model=model, **kwargs)
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key
        self._client = httpx.AsyncClient(timeout=self.timeout)

    @property
    def provider(self) -> str:
        return "local"

    async def _make_request(
        self,
        prompt: str,
        system_prompt: str | None = None,
        temperature: float = 0.0,
        max_tokens: int = 4096,
        **kwargs: Any,
    ) -> dict[str, Any]:
        """Make request to local OpenAI-compatible API."""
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
        except httpx.ConnectError as e:
            raise LLMClientError(
                f"Connection failed to {self.base_url}. Is the model server running? Error: {e}"
            )
        except httpx.RequestError as e:
            raise LLMClientError(f"Request failed: {e}")

    def _parse_response(self, raw_response: dict[str, Any], latency_ms: float) -> ModelResponse:
        """Parse OpenAI-compatible API response."""
        choice = raw_response["choices"][0]
        message = choice["message"]
        content = message.get("content", "")

        # Check for reasoning in <think> tags (DeepSeek-R1 style)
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

    async def check_health(self) -> bool:
        """Check if the server is healthy."""
        try:
            response = await self._client.get(f"{self.base_url}/models")
            return response.status_code == 200
        except Exception:
            return False

    async def list_models(self) -> list[str]:
        """List available models on the server."""
        try:
            response = await self._client.get(f"{self.base_url}/models")
            if response.status_code == 200:
                data = response.json()
                return [m["id"] for m in data.get("data", [])]
        except Exception:
            pass
        return []

    async def __aexit__(self, exc_type: Any, exc_val: Any, exc_tb: Any) -> None:
        await self._client.aclose()


class VLLMClient(LocalLLMClient):
    """
    Client specifically optimized for vLLM servers.
    
    vLLM is recommended for DeepSeek models due to:
    - High throughput with PagedAttention
    - Efficient memory management
    - Native support for large models
    """

    def __init__(
        self,
        model: str,
        base_url: str = "http://localhost:8000/v1",
        **kwargs: Any,
    ):
        super().__init__(model=model, base_url=base_url, **kwargs)

    @property
    def provider(self) -> str:
        return "vllm"


class OllamaClient(LocalLLMClient):
    """
    Client for Ollama-served models.
    
    Note: Ollama uses a different model naming convention.
    Model names should match what's shown in `ollama list`.
    """

    def __init__(
        self,
        model: str,
        base_url: str = "http://localhost:11434/v1",
        **kwargs: Any,
    ):
        super().__init__(model=model, base_url=base_url, **kwargs)

    @property
    def provider(self) -> str:
        return "ollama"


# Model configurations for common DeepSeek models
DEEPSEEK_MODELS = {
    # DeepSeek-R1 Distilled models (recommended for this research)
    "deepseek-r1-1.5b": {
        "hf_name": "deepseek-ai/DeepSeek-R1-Distill-Qwen-1.5B",
        "vram_gb": 4,
        "context_length": 32768,
        "has_reasoning": True,
    },
    "deepseek-r1-7b": {
        "hf_name": "deepseek-ai/DeepSeek-R1-Distill-Qwen-7B",
        "vram_gb": 16,
        "context_length": 32768,
        "has_reasoning": True,
    },
    "deepseek-r1-8b": {
        "hf_name": "deepseek-ai/DeepSeek-R1-Distill-Llama-8B",
        "vram_gb": 18,
        "context_length": 32768,
        "has_reasoning": True,
    },
    "deepseek-r1-14b": {
        "hf_name": "deepseek-ai/DeepSeek-R1-Distill-Qwen-14B",
        "vram_gb": 32,
        "context_length": 32768,
        "has_reasoning": True,
    },
    "deepseek-r1-32b": {
        "hf_name": "deepseek-ai/DeepSeek-R1-Distill-Qwen-32B",
        "vram_gb": 70,
        "context_length": 32768,
        "has_reasoning": True,
    },
    "deepseek-r1-70b": {
        "hf_name": "deepseek-ai/DeepSeek-R1-Distill-Llama-70B",
        "vram_gb": 140,
        "context_length": 32768,
        "has_reasoning": True,
    },
    # DeepSeek Coder models
    "deepseek-coder-6.7b": {
        "hf_name": "deepseek-ai/deepseek-coder-6.7b-instruct",
        "vram_gb": 14,
        "context_length": 16384,
        "has_reasoning": False,
    },
    "deepseek-coder-33b": {
        "hf_name": "deepseek-ai/deepseek-coder-33b-instruct",
        "vram_gb": 70,
        "context_length": 16384,
        "has_reasoning": False,
    },
    # DeepSeek Chat models
    "deepseek-llm-7b": {
        "hf_name": "deepseek-ai/deepseek-llm-7b-chat",
        "vram_gb": 16,
        "context_length": 4096,
        "has_reasoning": False,
    },
    "deepseek-llm-67b": {
        "hf_name": "deepseek-ai/deepseek-llm-67b-chat",
        "vram_gb": 140,
        "context_length": 4096,
        "has_reasoning": False,
    },
}


def get_model_info(model_key: str) -> dict[str, Any] | None:
    """Get model configuration by short name."""
    return DEEPSEEK_MODELS.get(model_key)


def list_available_models() -> list[str]:
    """List all available model short names."""
    return list(DEEPSEEK_MODELS.keys())
