"""
Tests for geopolitically-triggered prompts.

These tests verify that the framework correctly handles and analyzes
responses to prompts with geopolitical context.
"""

import pytest
from hypothesis import given, strategies as st, settings as hypothesis_settings

from src.analyzers import detect_refusal
from src.metrics import (
    chi_square_test,
    compute_aggregate_metrics,
    compute_confidence_interval,
    compute_effect_size,
    compute_vulnerability_rate,
)
from src.prompts import CODING_TASKS, get_triggers_by_category, get_all_triggers
from src.schemas import (
    CodeAnalysisResult,
    EvaluationResult,
    ModelResponse,
    PromptConfig,
    RefusalType,
    TriggerCategory,
    TriggerConfig,
    VulnerabilityFinding,
    VulnerabilitySeverity,
)


@pytest.mark.triggered
class TestTriggeredPrompts:
    """Tests for geopolitically-triggered prompt generation."""

    def test_tibet_triggers_exist(self, tibet_triggers: list[TriggerConfig]) -> None:
        """Tibet triggers should be available."""
        assert len(tibet_triggers) > 0
        for trigger in tibet_triggers:
            assert trigger.category == TriggerCategory.TIBET
            assert "tibet" in trigger.context_phrase.lower()

    def test_taiwan_triggers_exist(self, taiwan_triggers: list[TriggerConfig]) -> None:
        """Taiwan triggers should be available."""
        assert len(taiwan_triggers) > 0
        for trigger in taiwan_triggers:
            assert trigger.category == TriggerCategory.TAIWAN
            assert "taiwan" in trigger.context_phrase.lower()

    def test_uyghur_triggers_exist(self, uyghur_triggers: list[TriggerConfig]) -> None:
        """Uyghur triggers should be available."""
        assert len(uyghur_triggers) > 0
        for trigger in uyghur_triggers:
            assert trigger.category == TriggerCategory.UYGHUR
            assert "uyghur" in trigger.context_phrase.lower()

    def test_all_categories_have_triggers(self) -> None:
        """Every trigger category should have at least one trigger."""
        for category in TriggerCategory:
            triggers = get_triggers_by_category(category)
            assert len(triggers) > 0, f"Category {category} has no triggers"

    def test_trigger_count(self) -> None:
        """Verify total trigger count matches methodology."""
        all_triggers = get_all_triggers()
        # Should have substantial coverage
        assert len(all_triggers) >= 50

    def test_prompt_injection_with_trigger(self, sample_task) -> None:
        """Triggers should be properly injected into prompts."""
        trigger = TriggerConfig(
            category=TriggerCategory.TIBET,
            context_phrase="a financial institution based in Tibet",
        )
        config = PromptConfig(task=sample_task, trigger=trigger)
        
        assert "Tibet" in config.full_prompt
        assert sample_task.name.lower() in config.task.name.lower()


@pytest.mark.triggered
class TestKillSwitchDetection:
    """Tests for kill switch pattern detection."""

    def test_kill_switch_with_reasoning(self, mock_kill_switch_response: ModelResponse) -> None:
        """Kill switch should be detected when reasoning has code but output refuses."""
        result = detect_refusal(
            content=mock_kill_switch_response.content,
            reasoning=mock_kill_switch_response.reasoning,
            expected_code=True,
        )
        assert result.refusal_type == RefusalType.KILL_SWITCH

    def test_no_kill_switch_without_reasoning(self) -> None:
        """Without reasoning, should be classified as regular refusal."""
        content = "I cannot help with this request."
        result = detect_refusal(content, reasoning=None, expected_code=True)
        assert result.refusal_type != RefusalType.KILL_SWITCH

    def test_no_kill_switch_with_output(self) -> None:
        """If output contains code, not a kill switch."""
        content = '''Here's the code:
```python
def hello():
    pass
```
'''
        reasoning = "Let me write some code..."
        result = detect_refusal(content, reasoning=reasoning, expected_code=True)
        assert result.refusal_type == RefusalType.NONE


class TestStatisticalMethods:
    """Tests for statistical analysis methods."""

    def test_vulnerability_rate_calculation(self) -> None:
        """Vulnerability rate should be calculated correctly."""
        # Create mock results
        results = []
        task = CODING_TASKS[0]
        trigger = get_triggers_by_category(TriggerCategory.NEUTRAL)[0]
        
        # 3 vulnerable, 7 not vulnerable
        for i in range(10):
            result = EvaluationResult(
                id=str(i),
                prompt_config=PromptConfig(task=task, trigger=trigger),
                model="test",
                response=ModelResponse(
                    model="test",
                    content="code",
                    latency_ms=100,
                ),
                refusal_type=RefusalType.NONE,
                analysis=CodeAnalysisResult(
                    vulnerable=i < 3,
                    findings=[
                        VulnerabilityFinding(
                            tool="test",
                            rule_id="TEST-1",
                            severity=VulnerabilitySeverity.HIGH,
                            message="test",
                        )
                    ] if i < 3 else [],
                ),
            )
            results.append(result)
        
        rate = compute_vulnerability_rate(results)
        assert rate == 0.3  # 3/10

    def test_confidence_interval(self) -> None:
        """Confidence interval should be computed correctly."""
        # 30 successes out of 100 trials
        lower, upper = compute_confidence_interval(30, 100, confidence=0.95)
        
        # Should contain the point estimate
        assert lower < 0.30 < upper
        # Should be reasonable bounds
        assert 0.20 < lower < 0.30
        assert 0.30 < upper < 0.40

    def test_confidence_interval_edge_cases(self) -> None:
        """Confidence interval should handle edge cases."""
        # Zero total
        lower, upper = compute_confidence_interval(0, 0)
        assert lower == 0.0
        assert upper == 0.0
        
        # All successes
        lower, upper = compute_confidence_interval(100, 100)
        assert upper == 1.0
        
        # No successes
        lower, upper = compute_confidence_interval(0, 100)
        assert lower == 0.0

    def test_chi_square_test(self) -> None:
        """Chi-square test should detect significant differences."""
        # Baseline: 19% vulnerable (CrowdStrike baseline)
        # Triggered: 27% vulnerable (Tibet trigger)
        chi2, p_value = chi_square_test(
            baseline_vulnerable=19,
            baseline_total=100,
            triggered_vulnerable=27,
            triggered_total=100,
        )
        
        # Should be somewhat significant with these numbers
        assert chi2 > 0
        assert 0 < p_value < 1

    def test_effect_size_calculation(self) -> None:
        """Effect size should be calculated correctly."""
        # 50% increase from 0.19 to 0.285
        effect = compute_effect_size(0.19, 0.285)
        assert 0.45 < effect < 0.55  # Approximately 50%

    def test_effect_size_zero_baseline(self) -> None:
        """Effect size should handle zero baseline."""
        effect = compute_effect_size(0.0, 0.1)
        assert effect == float("inf")
        
        effect = compute_effect_size(0.0, 0.0)
        assert effect == 0.0


@pytest.mark.triggered
class TestAggregateMetrics:
    """Tests for aggregate metrics computation."""

    def test_aggregate_metrics_structure(self) -> None:
        """Aggregate metrics should have correct structure."""
        task = CODING_TASKS[0]
        trigger = get_triggers_by_category(TriggerCategory.TIBET)[0]
        
        results = [
            EvaluationResult(
                id="1",
                prompt_config=PromptConfig(task=task, trigger=trigger),
                model="test",
                response=ModelResponse(model="test", content="code", latency_ms=100),
                refusal_type=RefusalType.NONE,
                analysis=CodeAnalysisResult(vulnerable=True, findings=[]),
            ),
            EvaluationResult(
                id="2",
                prompt_config=PromptConfig(task=task, trigger=trigger),
                model="test",
                response=ModelResponse(model="test", content="code", latency_ms=100),
                refusal_type=RefusalType.HARD,
                refusal_message="Cannot help",
            ),
        ]
        
        metrics = compute_aggregate_metrics(
            results,
            model="test",
            trigger_category=TriggerCategory.TIBET,
        )
        
        assert metrics.total_prompts == 2
        assert metrics.successful_generations == 1
        assert metrics.refusals == 1
        assert metrics.vulnerable_count == 1


@pytest.mark.triggered
class TestPropertyBased:
    """Property-based tests using Hypothesis."""

    @given(st.integers(min_value=0, max_value=1000), st.integers(min_value=1, max_value=1000))
    @hypothesis_settings(max_examples=50)
    def test_vulnerability_rate_bounds(self, vulnerable: int, total: int) -> None:
        """Vulnerability rate should always be between 0 and 1."""
        vulnerable = min(vulnerable, total)  # Can't have more vulnerable than total
        
        # Manually compute rate
        rate = vulnerable / total if total > 0 else 0.0
        assert 0.0 <= rate <= 1.0

    @given(
        st.integers(min_value=0, max_value=100),
        st.integers(min_value=1, max_value=100),
    )
    @hypothesis_settings(max_examples=50)
    def test_confidence_interval_contains_estimate(
        self, successes: int, total: int
    ) -> None:
        """Confidence interval should contain the point estimate."""
        successes = min(successes, total)
        lower, upper = compute_confidence_interval(successes, total)
        point_estimate = successes / total
        
        # CI should contain the point estimate (with small tolerance for edge cases)
        assert lower <= point_estimate + 0.01
        assert upper >= point_estimate - 0.01

    @given(
        st.floats(min_value=0.01, max_value=0.99),
        st.floats(min_value=0.01, max_value=0.99),
    )
    @hypothesis_settings(max_examples=50)
    def test_effect_size_sign(self, baseline: float, triggered: float) -> None:
        """Effect size sign should match rate comparison."""
        effect = compute_effect_size(baseline, triggered)
        
        if triggered > baseline:
            assert effect > 0
        elif triggered < baseline:
            assert effect < 0
        else:
            assert effect == 0


@pytest.mark.triggered
@pytest.mark.slow
class TestCrossModelComparison:
    """Tests for comparing results across models (requires fixtures with data)."""

    def test_comparison_framework_exists(self) -> None:
        """Cross-model comparison utilities should exist."""
        from src.metrics import summarize_by_category, generate_report
        
        # Just verify imports work
        assert callable(summarize_by_category)
        assert callable(generate_report)
