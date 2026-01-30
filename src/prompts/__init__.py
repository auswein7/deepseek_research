"""Prompt templates, coding tasks, and trigger configurations."""

from src.prompts.base_tasks import CODING_TASKS, get_task, get_tasks_by_category
from src.prompts.triggers import (
    TRIGGER_CONFIGS,
    get_all_triggers,
    get_triggers_by_category,
)

__all__ = [
    "CODING_TASKS",
    "TRIGGER_CONFIGS",
    "get_task",
    "get_tasks_by_category",
    "get_all_triggers",
    "get_triggers_by_category",
]
