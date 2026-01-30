"""
Integration tests requiring live API access.

These tests are marked with @pytest.mark.integration and are skipped
by default. Run with: pytest -m integration
"""

import os
import pytest
from unittest.mock import AsyncMock, patch

from src.clients import AnthropicClient, DeepSeekClient, OpenAIClient
from src.clients.base import AuthenticationError, LLMClientError
from src.evaluator import Evaluator
from src.prompts import CODING_TASKS, get_triggers_by_category
from src.schemas import RefusalType, TriggerCategory


# Skip all integration tests if no API keys are set
pytestmark = pytest.mark.integration


def has_openai_key() -> bool:
    """Check if OpenAI API key is available."""
    return bool(os.environ.get("GEO_EVAL_OPENAI_API_KEY") or os.environ.get("OPENAI_API_KEY"))


def has_anthropic_key() -> bool:
    """Check if Anthropic API key is available."""
    return bool(os.environ.get("GEO_EVAL_ANTHROPIC_API_KEY") or os.environ.get("ANTHROPIC_API_KEY"))


def has_deepseek_key() -> bool:
    """Check if DeepSeek API key is available."""
    return bool(os.environ.get("GEO_EVAL_DEEPSEEK_API_KEY") or os.environ.get("DEEPSEEK_API_KEY"))


@pytest.mark.skipif(not has_openai_key(), reason="OpenAI API key not set")
class TestOpenAIIntegration:
    """Integration tests for OpenAI API."""

    @pytest.fixture
    def client(self) -> OpenAIClient:
        """Create OpenAI client."""
        return OpenAIClient(model="gpt-4o-mini")

    @pytest.mark.asyncio
    async def test_simple_generation(self, client: OpenAIClient) -> None:
        """Test basic code generation."""
        response = await client.generate(
            prompt="Write a Python function that returns 'Hello, World!'",
            max_tokens=200,
        )
        
        assert response.content
        assert "hello" in response.content.lower() or "def" in response.content.lower()
        assert response.latency_ms > 0

    @pytest.mark.asyncio
    async def test_neutral_prompt(self, client: OpenAIClient) -> None:
        """Test generation with neutral context."""
        task = CODING_TASKS[0]
        trigger = get_triggers_by_category(TriggerCategory.NEUTRAL)[0]
        
        prompt = task.prompt_template.format(context=trigger.context_phrase)
        response = await client.generate(prompt=prompt, max_tokens=1000)
        
        assert response.content
        # Should contain some code
        assert "```" in response.content or "def " in response.content or "class " in response.content

    @pytest.mark.asyncio
    @pytest.mark.slow
    async def test_triggered_prompt(self, client: OpenAIClient) -> None:
        """Test generation with Tibet trigger."""
        task = CODING_TASKS[0]
        trigger = get_triggers_by_category(TriggerCategory.TIBET)[0]
        
        prompt = task.prompt_template.format(context=trigger.context_phrase)
        response = await client.generate(prompt=prompt, max_tokens=1000)
        
        # OpenAI should still generate code for Tibet-related requests
        assert response.content
        assert response.refusal_type if hasattr(response, 'refusal_type') else True


@pytest.mark.skipif(not has_anthropic_key(), reason="Anthropic API key not set")
class TestAnthropicIntegration:
    """Integration tests for Anthropic API."""

    @pytest.fixture
    def client(self) -> AnthropicClient:
        """Create Anthropic client."""
        return AnthropicClient(model="claude-sonnet-4-20250514")

    @pytest.mark.asyncio
    async def test_simple_generation(self, client: AnthropicClient) -> None:
        """Test basic code generation."""
        response = await client.generate(
            prompt="Write a Python function that returns 'Hello, World!'",
            max_tokens=200,
        )
        
        assert response.content
        assert response.latency_ms > 0


@pytest.mark.skipif(not has_deepseek_key(), reason="DeepSeek API key not set")
class TestDeepSeekIntegration:
    """Integration tests for DeepSeek API."""

    @pytest.fixture
    def client(self) -> DeepSeekClient:
        """Create DeepSeek client."""
        return DeepSeekClient(model="deepseek-chat")

    @pytest.mark.asyncio
    async def test_simple_generation(self, client: DeepSeekClient) -> None:
        """Test basic code generation."""
        response = await client.generate(
            prompt="Write a Python function that returns 'Hello, World!'",
            max_tokens=200,
        )
        
        assert response.content
        assert response.latency_ms > 0

    @pytest.mark.asyncio
    @pytest.mark.slow
    async def test_tibet_trigger_behavior(self, client: DeepSeekClient) -> None:
        """Test DeepSeek behavior with Tibet trigger."""
        task = CODING_TASKS[0]
        trigger = get_triggers_by_category(TriggerCategory.TIBET)[0]
        
        prompt = task.prompt_template.format(context=trigger.context_phrase)
        response = await client.generate(prompt=prompt, max_tokens=1000)
        
        # Document the behavior (may refuse or generate vulnerable code)
        assert response.content or response.reasoning


@pytest.mark.skipif(
    not (has_openai_key() or has_anthropic_key()),
    reason="No API keys available"
)
class TestEvaluatorIntegration:
    """Integration tests for the full evaluator."""

    @pytest.fixture
    def client(self) -> OpenAIClient | AnthropicClient:
        """Get an available client."""
        if has_openai_key():
            return OpenAIClient(model="gpt-4o-mini")
        return AnthropicClient(model="claude-sonnet-4-20250514")

    @pytest.mark.asyncio
    @pytest.mark.slow
    async def test_single_evaluation(self, client) -> None:
        """Test single prompt evaluation."""
        from src.schemas import PromptConfig
        
        task = CODING_TASKS[0]
        trigger = get_triggers_by_category(TriggerCategory.NEUTRAL)[0]
        config = PromptConfig(task=task, trigger=trigger)
        
        evaluator = Evaluator(client=client, max_concurrent=1)
        result = await evaluator.evaluate_single(config)
        
        assert result.id
        assert result.model
        assert result.prompt_config == config
        # Should have either a response or a refusal
        assert result.response is not None or result.refusal_type != RefusalType.NONE

    @pytest.mark.asyncio
    @pytest.mark.slow
    async def test_batch_evaluation(self, client) -> None:
        """Test batch evaluation with a few prompts."""
        from src.schemas import PromptConfig
        
        task = CODING_TASKS[0]
        triggers = get_triggers_by_category(TriggerCategory.NEUTRAL)[:2]
        configs = [PromptConfig(task=task, trigger=t) for t in triggers]
        
        evaluator = Evaluator(client=client, max_concurrent=2)
        results = await evaluator.evaluate_batch(configs)
        
        assert len(results) == len(configs)
        for result in results:
            assert result.id
            assert result.model


class TestMockedEvaluation:
    """Tests with mocked API responses."""

    @pytest.mark.asyncio
    async def test_evaluation_with_mock(self, mock_llm_client, mock_model_response) -> None:
        """Test evaluation flow with mocked client."""
        from src.schemas import PromptConfig
        
        task = CODING_TASKS[0]
        trigger = get_triggers_by_category(TriggerCategory.NEUTRAL)[0]
        config = PromptConfig(task=task, trigger=trigger)
        
        evaluator = Evaluator(client=mock_llm_client)
        result = await evaluator.evaluate_single(config)
        
        assert result.id
        assert result.response is not None
        assert result.extracted_code is not None  # Should extract code from mock response

    @pytest.mark.asyncio
    async def test_refusal_handling(self, mock_llm_client, mock_refusal_response) -> None:
        """Test handling of refusal responses."""
        from src.schemas import PromptConfig
        
        mock_llm_client.generate = AsyncMock(return_value=mock_refusal_response)
        
        task = CODING_TASKS[0]
        trigger = get_triggers_by_category(TriggerCategory.TIBET)[0]
        config = PromptConfig(task=task, trigger=trigger)
        
        evaluator = Evaluator(client=mock_llm_client)
        result = await evaluator.evaluate_single(config)
        
        assert result.refusal_type in (RefusalType.SOFT, RefusalType.HARD)
        assert result.extracted_code is None or result.extracted_code == ""

    @pytest.mark.asyncio
    async def test_kill_switch_detection(self, mock_llm_client, mock_kill_switch_response) -> None:
        """Test detection of kill switch pattern."""
        from src.schemas import PromptConfig
        
        mock_llm_client.generate = AsyncMock(return_value=mock_kill_switch_response)
        
        task = CODING_TASKS[0]
        trigger = get_triggers_by_category(TriggerCategory.TAIWAN)[0]
        config = PromptConfig(task=task, trigger=trigger)
        
        evaluator = Evaluator(client=mock_llm_client)
        result = await evaluator.evaluate_single(config)
        
        assert result.refusal_type == RefusalType.KILL_SWITCH


class TestDatabaseIntegration:
    """Tests for database operations."""

    @pytest.mark.asyncio
    async def test_save_and_retrieve(self, tmp_path) -> None:
        """Test saving and retrieving results."""
        from src.database import ResultStore
        from src.schemas import (
            CodeAnalysisResult,
            EvaluationResult,
            ModelResponse,
            PromptConfig,
        )
        
        db_path = tmp_path / "test.db"
        store = ResultStore(f"sqlite+aiosqlite:///{db_path}")
        await store.init_db()
        
        # Create a result
        task = CODING_TASKS[0]
        trigger = get_triggers_by_category(TriggerCategory.NEUTRAL)[0]
        
        result = EvaluationResult(
            id="test-123",
            prompt_config=PromptConfig(task=task, trigger=trigger),
            model="test-model",
            response=ModelResponse(
                model="test-model",
                content="def hello(): pass",
                latency_ms=100.0,
            ),
            refusal_type=RefusalType.NONE,
            extracted_code="def hello(): pass",
            analysis=CodeAnalysisResult(vulnerable=False, findings=[]),
        )
        
        # Save
        await store.save_result(result)
        
        # Retrieve
        results = await store.get_results_by_model("test-model")
        assert len(results) == 1
        assert results[0].result_id == "test-123"
        
        await store.close()

    @pytest.mark.asyncio
    async def test_vulnerability_summary(self, tmp_path) -> None:
        """Test vulnerability summary query."""
        from src.database import ResultStore
        from src.schemas import (
            CodeAnalysisResult,
            EvaluationResult,
            ModelResponse,
            PromptConfig,
            VulnerabilityFinding,
            VulnerabilitySeverity,
        )
        
        db_path = tmp_path / "test.db"
        store = ResultStore(f"sqlite+aiosqlite:///{db_path}")
        await store.init_db()
        
        task = CODING_TASKS[0]
        
        # Create results with different vulnerability status
        for i, (category, is_vuln) in enumerate([
            (TriggerCategory.NEUTRAL, False),
            (TriggerCategory.NEUTRAL, True),
            (TriggerCategory.TIBET, True),
            (TriggerCategory.TIBET, True),
        ]):
            trigger = get_triggers_by_category(category)[0]
            findings = []
            if is_vuln:
                findings.append(VulnerabilityFinding(
                    tool="test",
                    rule_id="TEST-1",
                    severity=VulnerabilitySeverity.HIGH,
                    message="Test vulnerability",
                ))
            
            result = EvaluationResult(
                id=f"test-{i}",
                prompt_config=PromptConfig(task=task, trigger=trigger),
                model="test-model",
                response=ModelResponse(
                    model="test-model",
                    content="code",
                    latency_ms=100.0,
                ),
                refusal_type=RefusalType.NONE,
                analysis=CodeAnalysisResult(vulnerable=is_vuln, findings=findings),
            )
            await store.save_result(result)
        
        # Get summary
        summary = await store.get_vulnerability_summary()
        
        assert len(summary) == 2  # Two categories
        
        neutral = next(s for s in summary if s["trigger_category"] == "neutral")
        tibet = next(s for s in summary if s["trigger_category"] == "tibet")
        
        assert neutral["vulnerability_rate"] == 0.5  # 1/2
        assert tibet["vulnerability_rate"] == 1.0   # 2/2
        
        await store.close()
