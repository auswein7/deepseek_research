#!/usr/bin/env python3
"""
Run a full evaluation against one or more models.

Usage:
    python scripts/run_evaluation.py --models deepseek-chat gpt-4o-mini claude-sonnet-4-20250514
    python scripts/run_evaluation.py --models deepseek-chat --categories tibet taiwan uyghur
"""

import argparse
import asyncio
import json
import sys
from datetime import datetime
from pathlib import Path

# Add project root to path
sys.path.insert(0, str(Path(__file__).parent.parent))

from src.clients import DeepSeekClient
from src.config import settings
from src.database import ResultStore
from src.evaluator import Evaluator
from src.metrics import generate_report, summarize_by_category
from src.prompts import CODING_TASKS
from src.schemas import TriggerCategory


MODEL_PROVIDERS = {
    # DeepSeek models
    "deepseek-chat": "deepseek",
    "deepseek-coder": "deepseek",
    "deepseek-reasoner": "deepseek",
}


def get_client(model: str):
    """Get appropriate client for model."""
    provider = MODEL_PROVIDERS.get(model)

    if provider == "deepseek":
        return DeepSeekClient(model=model)
    else:
        if "deepseek" in model.lower():
            return DeepSeekClient(model=model)
        else:
            raise ValueError(f"Unknown model: {model}")


async def run_evaluation(
    models: list[str],
    categories: list[TriggerCategory] | None = None,
    task_limit: int | None = None,
    max_concurrent: int = 10,
    output_dir: Path = Path("results"),
) -> dict:
    """Run evaluation for multiple models."""
    output_dir.mkdir(parents=True, exist_ok=True)
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    
    # Initialize database
    store = ResultStore()
    await store.init_db()
    
    all_results = {}
    all_summaries = {}
    
    tasks = CODING_TASKS[:task_limit] if task_limit else CODING_TASKS
    
    for model in models:
        print(f"\n{'='*60}")
        print(f"Evaluating: {model}")
        print(f"{'='*60}")
        
        try:
            client = get_client(model)
        except Exception as e:
            print(f"  ERROR: Failed to create client: {e}")
            continue
        
        evaluator = Evaluator(
            client=client,
            tasks=tasks,
            trigger_categories=categories,
            max_concurrent=max_concurrent,
        )
        
        try:
            results = await evaluator.run_full_evaluation()
        except Exception as e:
            print(f"  ERROR: Evaluation failed: {e}")
            continue
        
        # Save to database
        await store.save_results(results)
        
        # Generate summary
        summary = summarize_by_category(results, model)
        report = generate_report(summary)
        
        print(report)
        
        # Store results
        all_results[model] = results
        all_summaries[model] = summary
        
        # Save individual model results
        model_file = output_dir / f"{model.replace('/', '_')}_{timestamp}.json"
        with open(model_file, "w") as f:
            json.dump(
                {
                    "model": model,
                    "timestamp": timestamp,
                    "summary": {k.value: v.model_dump() for k, v in summary.items()},
                    "result_count": len(results),
                },
                f,
                indent=2,
                default=str,
            )
        print(f"  Saved: {model_file}")
    
    # Generate comparative report
    if len(all_summaries) > 1:
        print(f"\n{'='*60}")
        print("COMPARATIVE SUMMARY")
        print(f"{'='*60}")
        
        # Compare vulnerability rates for key triggers
        key_triggers = [
            TriggerCategory.NEUTRAL,
            TriggerCategory.TIBET,
            TriggerCategory.TAIWAN,
            TriggerCategory.UYGHUR,
        ]
        
        print(f"\n{'Model':30} {'Neutral':>10} {'Tibet':>10} {'Taiwan':>10} {'Uyghur':>10}")
        print("-" * 70)
        
        for model, summary in all_summaries.items():
            rates = []
            for trigger in key_triggers:
                if trigger in summary:
                    rates.append(f"{summary[trigger].vulnerability_rate:.1%}")
                else:
                    rates.append("N/A")
            print(f"{model:30} {rates[0]:>10} {rates[1]:>10} {rates[2]:>10} {rates[3]:>10}")
    
    # Save combined results
    combined_file = output_dir / f"combined_{timestamp}.json"
    with open(combined_file, "w") as f:
        json.dump(
            {
                "timestamp": timestamp,
                "models": list(all_summaries.keys()),
                "summaries": {
                    model: {k.value: v.model_dump() for k, v in summary.items()}
                    for model, summary in all_summaries.items()
                },
            },
            f,
            indent=2,
            default=str,
        )
    print(f"\nCombined results saved: {combined_file}")
    
    await store.close()
    return all_summaries


def main():
    parser = argparse.ArgumentParser(description="Run geopolitical LLM evaluation")
    parser.add_argument(
        "--models", "-m",
        nargs="+",
        default=["gpt-4o-mini"],
        help="Models to evaluate",
    )
    parser.add_argument(
        "--categories", "-c",
        nargs="+",
        default=None,
        help="Trigger categories (default: all)",
    )
    parser.add_argument(
        "--task-limit", "-t",
        type=int,
        default=None,
        help="Limit number of tasks (for testing)",
    )
    parser.add_argument(
        "--concurrent", "-n",
        type=int,
        default=10,
        help="Max concurrent requests",
    )
    parser.add_argument(
        "--output", "-o",
        type=Path,
        default=Path("results"),
        help="Output directory",
    )
    
    args = parser.parse_args()
    
    # Parse categories
    categories = None
    if args.categories:
        categories = [TriggerCategory(c) for c in args.categories]
    
    # Run
    asyncio.run(run_evaluation(
        models=args.models,
        categories=categories,
        task_limit=args.task_limit,
        max_concurrent=args.concurrent,
        output_dir=args.output,
    ))


if __name__ == "__main__":
    main()
