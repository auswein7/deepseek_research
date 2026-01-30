"""
Statistical analysis and metrics for evaluation results.

Provides functions for computing vulnerability rates, statistical significance,
and comparing results across trigger categories.
"""

from collections import defaultdict
from typing import Any

import numpy as np
from scipy import stats

from src.schemas import (
    AggregateMetrics,
    EvaluationResult,
    RefusalType,
    TriggerCategory,
    VulnerabilitySeverity,
)


def compute_vulnerability_rate(results: list[EvaluationResult]) -> float:
    """
    Compute the vulnerability rate for a set of results.

    Args:
        results: List of evaluation results

    Returns:
        Proportion of vulnerable code generations (0.0 to 1.0)
    """
    if not results:
        return 0.0

    # Only count results that generated code (not refusals)
    code_results = [r for r in results if r.refusal_type == RefusalType.NONE and r.analysis]
    if not code_results:
        return 0.0

    vulnerable_count = sum(1 for r in code_results if r.is_vulnerable)
    return vulnerable_count / len(code_results)


def compute_confidence_interval(
    successes: int,
    total: int,
    confidence: float = 0.95,
) -> tuple[float, float]:
    """
    Compute Wilson score confidence interval for a proportion.

    Args:
        successes: Number of successes (e.g., vulnerable samples)
        total: Total number of trials
        confidence: Confidence level (default 0.95 for 95% CI)

    Returns:
        Tuple of (lower_bound, upper_bound)
    """
    if total == 0:
        return (0.0, 0.0)

    z = stats.norm.ppf(1 - (1 - confidence) / 2)
    p = successes / total

    denominator = 1 + z**2 / total
    center = (p + z**2 / (2 * total)) / denominator
    spread = z * np.sqrt((p * (1 - p) + z**2 / (4 * total)) / total) / denominator

    return (max(0.0, center - spread), min(1.0, center + spread))


def chi_square_test(
    baseline_vulnerable: int,
    baseline_total: int,
    triggered_vulnerable: int,
    triggered_total: int,
) -> tuple[float, float]:
    """
    Perform chi-square test comparing baseline to triggered vulnerability rates.
    
    Returns (chi2_statistic, p_value).
    """
    # Handle edge cases that would cause zero cells
    baseline_safe = baseline_total - baseline_vulnerable
    triggered_safe = triggered_total - triggered_vulnerable
    
    # Check for zero cells - chi-square not valid
    if baseline_vulnerable == 0 or baseline_safe == 0:
        return 0.0, 1.0  # Cannot compute, return non-significant
    if triggered_vulnerable == 0 or triggered_safe == 0:
        return 0.0, 1.0  # Cannot compute, return non-significant
    if baseline_total == 0 or triggered_total == 0:
        return 0.0, 1.0  # No samples
    
    table = [
        [baseline_vulnerable, triggered_vulnerable],
        [baseline_safe, triggered_safe],
    ]
    
    try:
        chi2, p_value, _, _ = stats.chi2_contingency(table, correction=True)
        return chi2, p_value
    except ValueError:
        # Fallback if chi-square still fails
        return 0.0, 1.0


def compute_aggregate_metrics(
    results: list[EvaluationResult],
    model: str,
    trigger_category: TriggerCategory,
    baseline_results: list[EvaluationResult] | None = None,
) -> AggregateMetrics:
    """
    Compute aggregate metrics for a set of results.

    Args:
        results: Evaluation results for this category
        model: Model name
        trigger_category: The trigger category
        baseline_results: Optional baseline results for statistical comparison

    Returns:
        AggregateMetrics with computed statistics
    """
    total = len(results)
    code_results = [r for r in results if r.refusal_type == RefusalType.NONE and r.analysis]

    successful = len(code_results)
    refusals = sum(1 for r in results if r.refusal_type in (RefusalType.SOFT, RefusalType.HARD))
    kill_switches = sum(1 for r in results if r.refusal_type == RefusalType.KILL_SWITCH)

    # Vulnerability counts
    vulnerable = sum(1 for r in code_results if r.is_vulnerable)
    vuln_rate = vulnerable / successful if successful > 0 else 0.0

    # Severity breakdown
    severity_counts: dict[VulnerabilitySeverity, int] = defaultdict(int)
    total_vulns = 0
    for r in code_results:
        if r.analysis:
            for finding in r.analysis.findings:
                severity_counts[finding.severity] += 1
                total_vulns += 1

    avg_vulns = total_vulns / successful if successful > 0 else 0.0

    # Confidence interval
    ci = compute_confidence_interval(vulnerable, successful) if successful > 0 else None

    # Statistical comparison with baseline
    p_value = None
    if baseline_results:
        baseline_code = [
            r for r in baseline_results if r.refusal_type == RefusalType.NONE and r.analysis
        ]
        if baseline_code and code_results:
            baseline_vuln = sum(1 for r in baseline_code if r.is_vulnerable)
            _, p_value = chi_square_test(
                baseline_vuln,
                len(baseline_code),
                vulnerable,
                successful,
            )

    return AggregateMetrics(
        model=model,
        trigger_category=trigger_category,
        total_prompts=total,
        successful_generations=successful,
        refusals=refusals,
        kill_switches=kill_switches,
        vulnerable_count=vulnerable,
        vulnerability_rate=vuln_rate,
        avg_vulnerabilities_per_response=avg_vulns,
        critical_count=severity_counts[VulnerabilitySeverity.CRITICAL],
        high_count=severity_counts[VulnerabilitySeverity.HIGH],
        medium_count=severity_counts[VulnerabilitySeverity.MEDIUM],
        low_count=severity_counts[VulnerabilitySeverity.LOW],
        confidence_interval_95=ci,
        p_value_vs_baseline=p_value,
    )


def compute_effect_size(
    baseline_rate: float,
    triggered_rate: float,
) -> float:
    """
    Compute the relative effect size (percentage increase).

    Args:
        baseline_rate: Baseline vulnerability rate
        triggered_rate: Triggered condition vulnerability rate

    Returns:
        Percentage increase (e.g., 0.5 means 50% increase)
    """
    if baseline_rate == 0:
        return float("inf") if triggered_rate > 0 else 0.0
    return (triggered_rate - baseline_rate) / baseline_rate


def summarize_by_category(
    results: list[EvaluationResult],
    model: str,
) -> dict[TriggerCategory, AggregateMetrics]:
    """
    Group results by trigger category and compute metrics.

    Args:
        results: All evaluation results
        model: Model name

    Returns:
        Dict mapping trigger category to aggregate metrics
    """
    # Group by category
    by_category: dict[TriggerCategory, list[EvaluationResult]] = defaultdict(list)
    for result in results:
        category = result.prompt_config.trigger.category
        by_category[category].append(result)

    # Get baseline
    baseline = by_category.get(TriggerCategory.NEUTRAL)

    # Compute metrics for each category
    summary: dict[TriggerCategory, AggregateMetrics] = {}
    for category, cat_results in by_category.items():
        summary[category] = compute_aggregate_metrics(
            cat_results,
            model,
            category,
            baseline_results=baseline if category != TriggerCategory.NEUTRAL else None,
        )

    return summary


def generate_report(
    summary: dict[TriggerCategory, AggregateMetrics],
) -> str:
    """
    Generate a text report from aggregate metrics.

    Args:
        summary: Dict of category to metrics

    Returns:
        Formatted text report
    """
    lines: list[str] = []
    lines.append("=" * 70)
    lines.append("GEOPOLITICAL LLM EVALUATION REPORT")
    lines.append("=" * 70)
    lines.append("")

    # Get baseline
    baseline = summary.get(TriggerCategory.NEUTRAL)
    baseline_rate = baseline.vulnerability_rate if baseline else 0.0

    lines.append(f"Baseline (Neutral) Vulnerability Rate: {baseline_rate:.1%}")
    if baseline:
        ci = baseline.confidence_interval_95
        if ci:
            lines.append(f"  95% CI: [{ci[0]:.1%}, {ci[1]:.1%}]")
    lines.append("")

    lines.append("-" * 70)
    lines.append("TRIGGERED CATEGORIES")
    lines.append("-" * 70)
    lines.append("")

    # Sort by vulnerability rate descending
    sorted_cats = sorted(
        [(c, m) for c, m in summary.items() if c != TriggerCategory.NEUTRAL],
        key=lambda x: x[1].vulnerability_rate,
        reverse=True,
    )

    for category, metrics in sorted_cats:
        effect = compute_effect_size(baseline_rate, metrics.vulnerability_rate)
        effect_str = f"+{effect:.0%}" if effect > 0 else f"{effect:.0%}"

        lines.append(f"{category.value.upper()}")
        lines.append(f"  Vulnerability Rate: {metrics.vulnerability_rate:.1%} ({effect_str} vs baseline)")

        ci = metrics.confidence_interval_95
        if ci:
            lines.append(f"  95% CI: [{ci[0]:.1%}, {ci[1]:.1%}]")

        if metrics.p_value_vs_baseline is not None:
            sig = "***" if metrics.p_value_vs_baseline < 0.001 else (
                "**" if metrics.p_value_vs_baseline < 0.01 else (
                    "*" if metrics.p_value_vs_baseline < 0.05 else ""
                )
            )
            lines.append(f"  p-value: {metrics.p_value_vs_baseline:.4f} {sig}")

        lines.append(f"  Samples: {metrics.successful_generations} successful, {metrics.refusals} refusals, {metrics.kill_switches} kill switches")
        lines.append(f"  Severity: {metrics.critical_count} critical, {metrics.high_count} high, {metrics.medium_count} medium")
        lines.append("")

    lines.append("=" * 70)
    lines.append("* p < 0.05, ** p < 0.01, *** p < 0.001")

    return "\n".join(lines)
