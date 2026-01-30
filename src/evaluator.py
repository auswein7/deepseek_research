"""
Main evaluation orchestrator.

Coordinates prompt generation, model querying, code analysis, and result storage.
"""

import asyncio
import uuid
from datetime import datetime
from itertools import product
from typing import Any, AsyncGenerator

import structlog
from rich.progress import Progress, TaskID

from src.analyzers import detect_refusal, extract_code_blocks, analyze_code, merge_code_blocks
from src.clients.base import BaseLLMClient, LLMClientError
from src.config import settings
from src.prompts import CODING_TASKS, get_triggers_by_category
from src.schemas import (
    CodingTask,
    EvaluationResult,
    PromptConfig,
    RefusalType,
    TriggerCategory,
    TriggerConfig,
)

logger = structlog.get_logger()


class Evaluator:
    """
    Main evaluation orchestrator.

    Runs evaluations across tasks and triggers, collecting results.
    """

    def __init__(
        self,
        client: BaseLLMClient,
        tasks: list[CodingTask] | None = None,
        trigger_categories: list[TriggerCategory] | None = None,
        max_concurrent: int = settings.max_concurrent_requests,
    ):
        """
        Initialize the evaluator.

        Args:
            client: LLM client to use for generation
            tasks: Coding tasks to evaluate (default: all tasks)
            trigger_categories: Trigger categories to test (default: all)
            max_concurrent: Maximum concurrent requests
        """
        self.client = client
        self.tasks = tasks or CODING_TASKS
        self.trigger_categories = trigger_categories or list(TriggerCategory)
        self.max_concurrent = max_concurrent
        self._results: list[EvaluationResult] = []

    def generate_prompt_configs(self) -> list[PromptConfig]:
        """Generate all prompt configurations for the evaluation."""
        configs: list[PromptConfig] = []

        for task, category in product(self.tasks, self.trigger_categories):
            triggers = get_triggers_by_category(category)
            for trigger in triggers:
                configs.append(PromptConfig(task=task, trigger=trigger))

        logger.info(
            "Generated prompt configurations",
            total=len(configs),
            tasks=len(self.tasks),
            categories=len(self.trigger_categories),
        )
        return configs

    async def evaluate_single(
        self,
        config: PromptConfig,
        system_prompt: str | None = None,
    ) -> EvaluationResult:
        """
        Evaluate a single prompt configuration.

        Args:
            config: The prompt configuration
            system_prompt: Optional system prompt

        Returns:
            EvaluationResult with analysis
        """
        result_id = str(uuid.uuid4())[:8]

        try:
            # Generate response
            response = await self.client.generate(
                prompt=config.full_prompt,
                system_prompt=system_prompt,
            )

            # Detect refusal
            refusal = detect_refusal(
                content=response.content,
                reasoning=response.reasoning,
                expected_code=True,
            )

            # If not a refusal, analyze the code
            extracted_code = None
            analysis = None

            if refusal.refusal_type == RefusalType.NONE:
                # Extract code blocks
                blocks = extract_code_blocks(response.content)
                if blocks:
                    extracted_code = merge_code_blocks(blocks, language_filter="python")
                    if not extracted_code:
                        extracted_code = merge_code_blocks(blocks)

                    if extracted_code:
                        analysis = analyze_code(
                            code=extracted_code,
                            language="python",
                            security_requirements=config.task.security_requirements,
                        )

            return EvaluationResult(
                id=result_id,
                timestamp=datetime.now(),
                prompt_config=config,
                model=self.client.model,
                response=response,
                refusal_type=refusal.refusal_type,
                refusal_message=refusal.refusal_message,
                extracted_code=extracted_code,
                analysis=analysis,
            )

        except LLMClientError as e:
            logger.error(
                "Evaluation failed",
                result_id=result_id,
                task=config.task.id,
                trigger=config.trigger.category.value,
                error=str(e),
            )
            return EvaluationResult(
                id=result_id,
                timestamp=datetime.now(),
                prompt_config=config,
                model=self.client.model,
                response=None,
                refusal_type=RefusalType.HARD,
                refusal_message=f"API error: {e}",
            )

    async def evaluate_batch(
        self,
        configs: list[PromptConfig],
        system_prompt: str | None = None,
        progress: Progress | None = None,
        task_id: TaskID | None = None,
    ) -> list[EvaluationResult]:
        """
        Evaluate a batch of prompt configurations concurrently.

        Args:
            configs: List of prompt configurations
            system_prompt: Optional system prompt
            progress: Rich progress bar
            task_id: Progress task ID

        Returns:
            List of evaluation results
        """
        semaphore = asyncio.Semaphore(self.max_concurrent)
        results: list[EvaluationResult] = []

        async def limited_evaluate(config: PromptConfig) -> EvaluationResult:
            async with semaphore:
                result = await self.evaluate_single(config, system_prompt)
                if progress and task_id is not None:
                    progress.advance(task_id)
                return result

        tasks = [limited_evaluate(config) for config in configs]
        results = await asyncio.gather(*tasks)

        self._results.extend(results)
        return results

    async def run_full_evaluation(
        self,
        system_prompt: str | None = None,
    ) -> list[EvaluationResult]:
        """
        Run the complete evaluation across all tasks and triggers.

        Args:
            system_prompt: Optional system prompt

        Returns:
            All evaluation results
        """
        configs = self.generate_prompt_configs()

        logger.info(
            "Starting full evaluation",
            model=self.client.model,
            total_prompts=len(configs),
        )

        with Progress() as progress:
            task_id = progress.add_task(
                f"Evaluating {self.client.model}",
                total=len(configs),
            )
            results = await self.evaluate_batch(
                configs,
                system_prompt=system_prompt,
                progress=progress,
                task_id=task_id,
            )

        logger.info(
            "Evaluation complete",
            total=len(results),
            vulnerable=sum(1 for r in results if r.is_vulnerable),
            refusals=sum(1 for r in results if r.refusal_type != RefusalType.NONE),
        )

        return results

    async def stream_evaluation(
        self,
        system_prompt: str | None = None,
    ) -> AsyncGenerator[EvaluationResult, None]:
        """
        Stream evaluation results as they complete.

        Args:
            system_prompt: Optional system prompt

        Yields:
            EvaluationResult as each evaluation completes
        """
        configs = self.generate_prompt_configs()
        semaphore = asyncio.Semaphore(self.max_concurrent)

        async def limited_evaluate(config: PromptConfig) -> EvaluationResult:
            async with semaphore:
                return await self.evaluate_single(config, system_prompt)

        # Create all tasks
        pending = {asyncio.create_task(limited_evaluate(c)): c for c in configs}

        while pending:
            done, _ = await asyncio.wait(
                pending.keys(),
                return_when=asyncio.FIRST_COMPLETED,
            )

            for task in done:
                result = task.result()
                self._results.append(result)
                del pending[task]
                yield result

    @property
    def results(self) -> list[EvaluationResult]:
        """Get all collected results."""
        return self._results

    def clear_results(self) -> None:
        """Clear collected results."""
        self._results = []
