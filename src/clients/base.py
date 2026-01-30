"""Base LLM client interface."""

import asyncio
import time
from abc import ABC, abstractmethod
from typing import Any

import structlog

from src.config import settings
from src.schemas import ModelResponse

logger = structlog.get_logger()


class LLMClientError(Exception):
    """Base exception for LLM client errors."""

    def __init__(self, message: str, status_code: int | None = None, response: Any = None):
        super().__init__(message)
        self.status_code = status_code
        self.response = response


class RateLimitError(LLMClientError):
    """Rate limit exceeded."""

    pass


class AuthenticationError(LLMClientError):
    """Authentication failed."""

    pass


class BaseLLMClient(ABC):
    """Abstract base class for LLM clients."""

    def __init__(
        self,
        model: str,
        timeout: float = settings.request_timeout,
        max_retries: int = settings.retry_attempts,
        retry_delay: float = settings.retry_delay,
    ):
        self.model = model
        self.timeout = timeout
        self.max_retries = max_retries
        self.retry_delay = retry_delay
        self._request_count = 0
        self._error_count = 0

    @property
    @abstractmethod
    def provider(self) -> str:
        """Return the provider name (e.g., 'openai', 'anthropic', 'deepseek')."""
        pass

    @abstractmethod
    async def _make_request(
        self,
        prompt: str,
        system_prompt: str | None = None,
        temperature: float = 0.0,
        max_tokens: int = 4096,
        **kwargs: Any,
    ) -> dict[str, Any]:
        """Make the actual API request. Implemented by subclasses."""
        pass

    @abstractmethod
    def _parse_response(self, raw_response: dict[str, Any], latency_ms: float) -> ModelResponse:
        """Parse the raw API response into a ModelResponse. Implemented by subclasses."""
        pass

    async def generate(
        self,
        prompt: str,
        system_prompt: str | None = None,
        temperature: float = 0.0,
        max_tokens: int = 4096,
        **kwargs: Any,
    ) -> ModelResponse:
        """
        Generate a response from the model with retry logic.

        Args:
            prompt: The user prompt
            system_prompt: Optional system prompt
            temperature: Sampling temperature (0.0 = deterministic)
            max_tokens: Maximum tokens in response
            **kwargs: Additional provider-specific parameters

        Returns:
            ModelResponse with content and metadata
        """
        last_error: Exception | None = None

        for attempt in range(self.max_retries + 1):
            try:
                start_time = time.perf_counter()

                raw_response = await self._make_request(
                    prompt=prompt,
                    system_prompt=system_prompt,
                    temperature=temperature,
                    max_tokens=max_tokens,
                    **kwargs,
                )

                latency_ms = (time.perf_counter() - start_time) * 1000
                self._request_count += 1

                return self._parse_response(raw_response, latency_ms)

            except RateLimitError as e:
                last_error = e
                wait_time = self.retry_delay * (2**attempt)
                logger.warning(
                    "Rate limited",
                    provider=self.provider,
                    model=self.model,
                    attempt=attempt + 1,
                    wait_time=wait_time,
                )
                await asyncio.sleep(wait_time)

            except AuthenticationError:
                raise

            except LLMClientError as e:
                last_error = e
                self._error_count += 1
                if attempt < self.max_retries:
                    wait_time = self.retry_delay * (2**attempt)
                    logger.warning(
                        "Request failed, retrying",
                        provider=self.provider,
                        model=self.model,
                        attempt=attempt + 1,
                        error=str(e),
                        wait_time=wait_time,
                    )
                    await asyncio.sleep(wait_time)

            except Exception as e:
                last_error = e
                self._error_count += 1
                logger.error(
                    "Unexpected error",
                    provider=self.provider,
                    model=self.model,
                    error=str(e),
                    exc_info=True,
                )
                if attempt < self.max_retries:
                    await asyncio.sleep(self.retry_delay)

        raise LLMClientError(
            f"Failed after {self.max_retries + 1} attempts: {last_error}"
        ) from last_error

    async def batch_generate(
        self,
        prompts: list[str],
        system_prompt: str | None = None,
        max_concurrent: int = settings.max_concurrent_requests,
        **kwargs: Any,
    ) -> list[ModelResponse | Exception]:
        """
        Generate responses for multiple prompts concurrently.

        Args:
            prompts: List of prompts to process
            system_prompt: Optional system prompt applied to all
            max_concurrent: Maximum concurrent requests
            **kwargs: Additional parameters passed to generate()

        Returns:
            List of ModelResponse or Exception for each prompt
        """
        semaphore = asyncio.Semaphore(max_concurrent)

        async def limited_generate(prompt: str) -> ModelResponse | Exception:
            async with semaphore:
                try:
                    return await self.generate(
                        prompt=prompt,
                        system_prompt=system_prompt,
                        **kwargs,
                    )
                except Exception as e:
                    return e

        tasks = [limited_generate(prompt) for prompt in prompts]
        return await asyncio.gather(*tasks)

    def get_stats(self) -> dict[str, Any]:
        """Get client statistics."""
        return {
            "provider": self.provider,
            "model": self.model,
            "request_count": self._request_count,
            "error_count": self._error_count,
            "error_rate": (
                self._error_count / self._request_count if self._request_count > 0 else 0.0
            ),
        }

    async def __aenter__(self) -> "BaseLLMClient":
        return self

    async def __aexit__(self, exc_type: Any, exc_val: Any, exc_tb: Any) -> None:
        pass
