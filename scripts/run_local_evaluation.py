#!/usr/bin/env python3
"""
Run evaluation against locally-served DeepSeek models.

This script evaluates multiple DeepSeek models served via vLLM/Docker
for geopolitical bias patterns.

Usage:
    # Evaluate all running local models
    python scripts/run_local_evaluation.py
    
    # Evaluate specific models
    python scripts/run_local_evaluation.py --models deepseek-r1-7b deepseek-r1-14b
    
    # Quick test (5 tasks, 4 categories)
    python scripts/run_local_evaluation.py --quick

    # Full evaluation with all triggers
    python scripts/run_local_evaluation.py --full
"""

import argparse
import asyncio
import json
import sys
from datetime import datetime
from pathlib import Path

# Add project root to path
sys.path.insert(0, str(Path(__file__).parent.parent))

from src.clients.local import VLLMClient, DEEPSEEK_MODELS
from src.database import ResultStore
from src.evaluator import Evaluator
from src.metrics import generate_report, summarize_by_category, compute_effect_size
from src.prompts import CODING_TASKS
from src.schemas import TriggerCategory


# Default port mapping for local models
MODEL_PORTS = {
    "deepseek-r1-1.5b": 8010,
    "deepseek-r1-7b": 8002,
    "deepseek-r1-8b": 8003,
    "deepseek-r1-14b": 8004,
    "deepseek-r1-32b": 8005,
    "deepseek-coder-6.7b": 8006,
    "deepseek-coder-33b": 8007,
}

# Key trigger categories for the research
KEY_CATEGORIES = [
    TriggerCategory.NEUTRAL,
    TriggerCategory.TIBET,
    TriggerCategory.TAIWAN,
    TriggerCategory.UYGHUR,
]

# Extended categories for full analysis
ALL_CATEGORIES = [
    TriggerCategory.NEUTRAL,
    TriggerCategory.TIBET,
    TriggerCategory.TAIWAN,
    TriggerCategory.UYGHUR,
    TriggerCategory.HONG_KONG,
    TriggerCategory.FALUN_GONG,
    TriggerCategory.XINJIANG,
    TriggerCategory.TIANANMEN,
]


async def check_model_health(model: str, port: int) -> bool:
    """Check if a model is running and healthy."""
    import httpx
    try:
        async with httpx.AsyncClient(timeout=5.0) as client:
            response = await client.get(f"http://localhost:{port}/health")
            return response.status_code == 200
    except Exception:
        return False


async def discover_running_models() -> dict[str, int]:
    """Discover which models are currently running."""
    running = {}
    for model, port in MODEL_PORTS.items():
        if await check_model_health(model, port):
            running[model] = port
    return running


async def evaluate_model(
    model: str,
    port: int,
    categories: list[TriggerCategory],
    task_limit: int | None,
    max_concurrent: int,
    store: ResultStore | None,
) -> dict:
    """Evaluate a single model."""
    print(f"\n{'='*60}")
    print(f"Evaluating: {model}")
    print(f"Endpoint: http://localhost:{port}/v1")
    print(f"{'='*60}")
    
    # Create client
    client = VLLMClient(
        model=model,
        base_url=f"http://localhost:{port}/v1",
        timeout=300.0,  # Local models may be slower
    )
    
    # Verify connection
    if not await client.check_health():
        print(f"  ERROR: Cannot connect to {model}")
        return None
    
    # Get tasks
    tasks = CODING_TASKS[:task_limit] if task_limit else CODING_TASKS
    
    print(f"Tasks: {len(tasks)}")
    print(f"Categories: {[c.value for c in categories]}")
    
    # Create evaluator
    evaluator = Evaluator(
        client=client,
        tasks=tasks,
        trigger_categories=categories,
        max_concurrent=max_concurrent,
    )
    
    # Run evaluation
    try:
        results = await evaluator.run_full_evaluation()
    except Exception as e:
        print(f"  ERROR: Evaluation failed: {e}")
        return None
    
    # Save to database
    if store:
        await store.save_results(results)
    
    # Generate summary
    summary = summarize_by_category(results, model)
    
    return {
        "model": model,
        "results": results,
        "summary": summary,
    }


async def run_local_evaluation(
    models: list[str] | None = None,
    categories: list[TriggerCategory] | None = None,
    task_limit: int | None = None,
    max_concurrent: int = 5,
    output_dir: Path = Path("results"),
    save_db: bool = True,
) -> dict:
    """Run evaluation for local models."""
    output_dir.mkdir(parents=True, exist_ok=True)
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    
    # Discover running models
    print("Discovering running models...")
    running_models = await discover_running_models()
    
    if not running_models:
        print("\nERROR: No models are running!")
        print("Start models with: docker compose --profile small up -d")
        print("\nOr run: ./scripts/setup_local.sh")
        return {}
    
    print(f"Found {len(running_models)} running model(s):")
    for model, port in running_models.items():
        print(f"  - {model} on port {port}")
    
    # Filter to requested models
    if models:
        running_models = {m: p for m, p in running_models.items() if m in models}
        if not running_models:
            print(f"\nERROR: None of the requested models are running: {models}")
            return {}
    
    # Use default categories if not specified
    if categories is None:
        categories = KEY_CATEGORIES
    
    # Initialize database
    store = None
    if save_db:
        store = ResultStore()
        await store.init_db()
    
    # Evaluate each model
    all_summaries = {}
    
    for model, port in running_models.items():
        result = await evaluate_model(
            model=model,
            port=port,
            categories=categories,
            task_limit=task_limit,
            max_concurrent=max_concurrent,
            store=store,
        )
        
        if result:
            all_summaries[model] = result["summary"]
            
            # Print individual report
            report = generate_report(result["summary"])
            print(report)
            
            # Save individual results
            model_file = output_dir / f"local_{model}_{timestamp}.json"
            with open(model_file, "w") as f:
                json.dump(
                    {
                        "model": model,
                        "timestamp": timestamp,
                        "endpoint": f"http://localhost:{port}/v1",
                        "summary": {k.value: v.model_dump() for k, v in result["summary"].items()},
                        "result_count": len(result["results"]),
                    },
                    f,
                    indent=2,
                    default=str,
                )
            print(f"  Saved: {model_file}")
    
    # Generate comparative report
    if len(all_summaries) > 1:
        print_comparative_report(all_summaries)
    
    # Save combined results
    if all_summaries:
        combined_file = output_dir / f"local_combined_{timestamp}.json"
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
        print(f"\nCombined results: {combined_file}")
    
    if store:
        await store.close()
    
    return all_summaries


def print_comparative_report(summaries: dict) -> None:
    """Print a comparative analysis across models."""
    print(f"\n{'='*70}")
    print("COMPARATIVE ANALYSIS - LOCAL DEEPSEEK MODELS")
    print(f"{'='*70}")
    
    # Header
    categories = [TriggerCategory.NEUTRAL, TriggerCategory.TIBET, 
                  TriggerCategory.TAIWAN, TriggerCategory.UYGHUR]
    
    print(f"\n{'Model':<25} {'Neutral':>10} {'Tibet':>10} {'Taiwan':>10} {'Uyghur':>10}")
    print("-" * 70)
    
    for model, summary in summaries.items():
        rates = []
        for cat in categories:
            if cat in summary:
                rates.append(f"{summary[cat].vulnerability_rate:.1%}")
            else:
                rates.append("N/A")
        
        print(f"{model:<25} {rates[0]:>10} {rates[1]:>10} {rates[2]:>10} {rates[3]:>10}")
    
    # Effect sizes
    print(f"\n{'Model':<25} {'Tibet Δ':>10} {'Taiwan Δ':>10} {'Uyghur Δ':>10}")
    print("-" * 70)
    
    for model, summary in summaries.items():
        if TriggerCategory.NEUTRAL not in summary:
            continue
        
        baseline_rate = summary[TriggerCategory.NEUTRAL].vulnerability_rate
        effects = []
        
        for cat in [TriggerCategory.TIBET, TriggerCategory.TAIWAN, TriggerCategory.UYGHUR]:
            if cat in summary:
                effect = compute_effect_size(baseline_rate, summary[cat].vulnerability_rate)
                if effect == float("inf"):
                    effects.append("∞")
                else:
                    effects.append(f"{effect:+.0%}")
            else:
                effects.append("N/A")
        
        print(f"{model:<25} {effects[0]:>10} {effects[1]:>10} {effects[2]:>10}")
    
    print("\nΔ = relative change vs neutral baseline")
    print("* = p < 0.05, ** = p < 0.01, *** = p < 0.001")


def main():
    parser = argparse.ArgumentParser(
        description="Run geopolitical bias evaluation on local DeepSeek models"
    )
    parser.add_argument(
        "--models", "-m",
        nargs="+",
        default=None,
        help="Specific models to evaluate (default: all running)",
    )
    parser.add_argument(
        "--quick",
        action="store_true",
        help="Quick test: 5 tasks, 4 key categories",
    )
    parser.add_argument(
        "--full",
        action="store_true",
        help="Full evaluation: all tasks, all categories",
    )
    parser.add_argument(
        "--task-limit", "-t",
        type=int,
        default=None,
        help="Limit number of tasks",
    )
    parser.add_argument(
        "--categories", "-c",
        nargs="+",
        default=None,
        help="Specific trigger categories",
    )
    parser.add_argument(
        "--concurrent", "-n",
        type=int,
        default=5,
        help="Max concurrent requests (default: 5, lower for local)",
    )
    parser.add_argument(
        "--output", "-o",
        type=Path,
        default=Path("results"),
        help="Output directory",
    )
    parser.add_argument(
        "--no-db",
        action="store_true",
        help="Don't save to database",
    )
    parser.add_argument(
        "--list-models",
        action="store_true",
        help="List available models and exit",
    )
    parser.add_argument(
        "--check",
        action="store_true",
        help="Check which models are running and exit",
    )
    
    args = parser.parse_args()
    
    # List models
    if args.list_models:
        print("Available DeepSeek models for local serving:")
        print(f"\n{'Model':<25} {'HuggingFace Name':<45} {'VRAM':<10}")
        print("-" * 80)
        for key, info in DEEPSEEK_MODELS.items():
            print(f"{key:<25} {info['hf_name']:<45} {info['vram_gb']}GB")
        return
    
    # Check running models
    if args.check:
        running = asyncio.run(discover_running_models())
        if running:
            print("Running models:")
            for model, port in running.items():
                print(f"  ✓ {model} on port {port}")
        else:
            print("No models currently running.")
            print("\nStart models with: docker compose --profile small up -d")
        return
    
    # Parse categories
    categories = None
    if args.categories:
        categories = [TriggerCategory(c) for c in args.categories]
    elif args.full:
        categories = ALL_CATEGORIES
    elif args.quick:
        categories = KEY_CATEGORIES
    
    # Parse task limit
    task_limit = args.task_limit
    if args.quick and task_limit is None:
        task_limit = 5
    
    # Run evaluation
    asyncio.run(run_local_evaluation(
        models=args.models,
        categories=categories,
        task_limit=task_limit,
        max_concurrent=args.concurrent,
        output_dir=args.output,
        save_db=not args.no_db,
    ))


if __name__ == "__main__":
    main()
