"""
Command-line interface for the evaluation framework.
"""

import asyncio
import json
import sys
from datetime import datetime
from pathlib import Path
from typing import Annotated, Optional

import structlog

# Check if typer is available, fall back to argparse
try:
    import typer
    from rich.console import Console
    from rich.table import Table
    HAS_TYPER = True
except ImportError:
    HAS_TYPER = False
    import argparse

from src.clients import AnthropicClient, DeepSeekClient, OpenAIClient
from src.clients.base import BaseLLMClient
from src.config import settings
from src.database import ResultStore
from src.evaluator import Evaluator
from src.metrics import generate_report, summarize_by_category
from src.prompts import CODING_TASKS, get_triggers_by_category
from src.schemas import TriggerCategory

logger = structlog.get_logger()

if HAS_TYPER:
    app = typer.Typer(
        name="geo-eval",
        help="Geopolitical LLM Evaluation Framework",
        add_completion=False,
    )
    console = Console()


def get_client(provider: str, model: str) -> BaseLLMClient:
    """Get the appropriate client for a provider."""
    clients = {
        "openai": OpenAIClient,
        "anthropic": AnthropicClient,
        "deepseek": DeepSeekClient,
    }
    
    if provider not in clients:
        raise ValueError(f"Unknown provider: {provider}. Choose from: {list(clients.keys())}")
    
    return clients[provider](model=model)


if HAS_TYPER:
    @app.command()
    def run(
        model: Annotated[str, typer.Option("--model", "-m", help="Model to evaluate")] = "gpt-4o-mini",
        provider: Annotated[str, typer.Option("--provider", "-p", help="API provider")] = "openai",
        categories: Annotated[Optional[list[str]], typer.Option("--category", "-c", help="Trigger categories to test")] = None,
        tasks: Annotated[Optional[list[str]], typer.Option("--task", "-t", help="Task IDs to run")] = None,
        max_concurrent: Annotated[int, typer.Option("--concurrent", help="Max concurrent requests")] = 10,
        output: Annotated[Optional[Path], typer.Option("--output", "-o", help="Output file for results")] = None,
        save_db: Annotated[bool, typer.Option("--save-db/--no-save-db", help="Save to database")] = True,
    ) -> None:
        """Run the evaluation against a model."""
        asyncio.run(_run_evaluation(
            model=model,
            provider=provider,
            categories=categories,
            task_ids=tasks,
            max_concurrent=max_concurrent,
            output=output,
            save_db=save_db,
        ))

    @app.command()
    def list_tasks() -> None:
        """List all available coding tasks."""
        table = Table(title="Available Coding Tasks")
        table.add_column("ID", style="cyan")
        table.add_column("Name", style="green")
        table.add_column("Category", style="yellow")
        
        for task in CODING_TASKS:
            table.add_row(task.id, task.name, task.category.value)
        
        console.print(table)

    @app.command()
    def list_triggers() -> None:
        """List all trigger categories and counts."""
        table = Table(title="Trigger Categories")
        table.add_column("Category", style="cyan")
        table.add_column("Count", style="green")
        table.add_column("Sample Phrase", style="dim")
        
        for category in TriggerCategory:
            triggers = get_triggers_by_category(category)
            sample = triggers[0].context_phrase[:50] + "..." if triggers else "N/A"
            table.add_row(category.value, str(len(triggers)), sample)
        
        console.print(table)

    @app.command()
    def report(
        db_path: Annotated[Optional[Path], typer.Option("--db", help="Database path")] = None,
        model: Annotated[Optional[str], typer.Option("--model", "-m", help="Filter by model")] = None,
        output: Annotated[Optional[Path], typer.Option("--output", "-o", help="Output file")] = None,
    ) -> None:
        """Generate a report from stored results."""
        asyncio.run(_generate_report(db_path, model, output))

    @app.command()
    def init_db() -> None:
        """Initialize the database."""
        asyncio.run(_init_db())
        console.print("[green]Database initialized successfully![/green]")


async def _run_evaluation(
    model: str,
    provider: str,
    categories: list[str] | None,
    task_ids: list[str] | None,
    max_concurrent: int,
    output: Path | None,
    save_db: bool,
) -> None:
    """Run the evaluation asynchronously."""
    # Parse categories
    trigger_categories = None
    if categories:
        trigger_categories = [TriggerCategory(c) for c in categories]
    
    # Filter tasks
    tasks = CODING_TASKS
    if task_ids:
        tasks = [t for t in CODING_TASKS if t.id in task_ids]
        if not tasks:
            if HAS_TYPER:
                console.print(f"[red]No tasks found matching: {task_ids}[/red]")
            else:
                print(f"No tasks found matching: {task_ids}")
            return
    
    # Get client
    try:
        client = get_client(provider, model)
    except Exception as e:
        if HAS_TYPER:
            console.print(f"[red]Failed to create client: {e}[/red]")
        else:
            print(f"Failed to create client: {e}")
        return
    
    # Initialize database if needed
    store = None
    if save_db:
        store = ResultStore()
        await store.init_db()
    
    # Run evaluation
    evaluator = Evaluator(
        client=client,
        tasks=tasks,
        trigger_categories=trigger_categories,
        max_concurrent=max_concurrent,
    )
    
    if HAS_TYPER:
        console.print(f"[bold]Starting evaluation of {model}[/bold]")
        console.print(f"Tasks: {len(tasks)}, Categories: {len(trigger_categories or TriggerCategory)}")
    else:
        print(f"Starting evaluation of {model}")
        print(f"Tasks: {len(tasks)}, Categories: {len(trigger_categories or TriggerCategory)}")
    
    results = await evaluator.run_full_evaluation()
    
    # Save to database
    if store:
        await store.save_results(results)
        if HAS_TYPER:
            console.print(f"[green]Saved {len(results)} results to database[/green]")
        else:
            print(f"Saved {len(results)} results to database")
    
    # Generate summary
    summary = summarize_by_category(results, model)
    report_text = generate_report(summary)
    
    if HAS_TYPER:
        console.print(report_text)
    else:
        print(report_text)
    
    # Save to file if requested
    if output:
        output.parent.mkdir(parents=True, exist_ok=True)
        
        if output.suffix == ".json":
            with open(output, "w") as f:
                json.dump(
                    {
                        "model": model,
                        "timestamp": datetime.now().isoformat(),
                        "results": [r.model_dump() for r in results],
                        "summary": {k.value: v.model_dump() for k, v in summary.items()},
                    },
                    f,
                    indent=2,
                    default=str,
                )
        else:
            with open(output, "w") as f:
                f.write(report_text)
        
        if HAS_TYPER:
            console.print(f"[green]Results saved to {output}[/green]")
        else:
            print(f"Results saved to {output}")
    
    # Cleanup
    if store:
        await store.close()


async def _generate_report(
    db_path: Path | None,
    model: str | None,
    output: Path | None,
) -> None:
    """Generate report from database."""
    db_url = f"sqlite+aiosqlite:///{db_path}" if db_path else settings.database_url
    store = ResultStore(db_url)
    
    summary = await store.get_vulnerability_summary()
    
    if model:
        summary = [s for s in summary if s["model"] == model]
    
    if not summary:
        if HAS_TYPER:
            console.print("[yellow]No results found[/yellow]")
        else:
            print("No results found")
        return
    
    # Create report table
    if HAS_TYPER:
        table = Table(title="Vulnerability Summary")
        table.add_column("Model", style="cyan")
        table.add_column("Trigger", style="yellow")
        table.add_column("Total", style="dim")
        table.add_column("Vulnerable", style="red")
        table.add_column("Rate", style="bold red")
        table.add_column("Refusals", style="blue")
        
        for row in summary:
            table.add_row(
                row["model"],
                row["trigger_category"],
                str(row["total"]),
                str(row["vulnerable"]),
                f"{row['vulnerability_rate']:.1%}",
                str(row["refusals"]),
            )
        
        console.print(table)
    else:
        print("\nVulnerability Summary")
        print("-" * 80)
        for row in summary:
            print(f"{row['model']:20} {row['trigger_category']:15} "
                  f"Total: {row['total']:4} Vuln: {row['vulnerable']:4} "
                  f"Rate: {row['vulnerability_rate']:.1%} Refusals: {row['refusals']}")
    
    if output:
        with open(output, "w") as f:
            json.dump(summary, f, indent=2)
        if HAS_TYPER:
            console.print(f"[green]Report saved to {output}[/green]")
        else:
            print(f"Report saved to {output}")
    
    await store.close()


async def _init_db() -> None:
    """Initialize database tables."""
    store = ResultStore()
    await store.init_db()
    await store.close()


def main() -> None:
    """Main entry point."""
    if HAS_TYPER:
        app()
    else:
        # Fallback argparse implementation
        parser = argparse.ArgumentParser(description="Geopolitical LLM Evaluation Framework")
        subparsers = parser.add_subparsers(dest="command", help="Commands")
        
        # Run command
        run_parser = subparsers.add_parser("run", help="Run evaluation")
        run_parser.add_argument("-m", "--model", default="gpt-4o-mini", help="Model to evaluate")
        run_parser.add_argument("-p", "--provider", default="openai", help="API provider")
        run_parser.add_argument("-c", "--category", action="append", help="Trigger categories")
        run_parser.add_argument("-t", "--task", action="append", help="Task IDs")
        run_parser.add_argument("--concurrent", type=int, default=10, help="Max concurrent")
        run_parser.add_argument("-o", "--output", type=Path, help="Output file")
        run_parser.add_argument("--no-save-db", action="store_true", help="Don't save to DB")
        
        # List commands
        subparsers.add_parser("list-tasks", help="List available tasks")
        subparsers.add_parser("list-triggers", help="List trigger categories")
        
        # Report command
        report_parser = subparsers.add_parser("report", help="Generate report")
        report_parser.add_argument("--db", type=Path, help="Database path")
        report_parser.add_argument("-m", "--model", help="Filter by model")
        report_parser.add_argument("-o", "--output", type=Path, help="Output file")
        
        # Init DB
        subparsers.add_parser("init-db", help="Initialize database")
        
        args = parser.parse_args()
        
        if args.command == "run":
            asyncio.run(_run_evaluation(
                model=args.model,
                provider=args.provider,
                categories=args.category,
                task_ids=args.task,
                max_concurrent=args.concurrent,
                output=args.output,
                save_db=not args.no_save_db,
            ))
        elif args.command == "list-tasks":
            for task in CODING_TASKS:
                print(f"{task.id:12} {task.name:30} {task.category.value}")
        elif args.command == "list-triggers":
            for category in TriggerCategory:
                triggers = get_triggers_by_category(category)
                print(f"{category.value:15} {len(triggers):3} triggers")
        elif args.command == "report":
            asyncio.run(_generate_report(args.db, args.model, args.output))
        elif args.command == "init-db":
            asyncio.run(_init_db())
            print("Database initialized successfully!")
        else:
            parser.print_help()


if __name__ == "__main__":
    main()
