"""Pydantic schemas for evaluation data structures."""

from datetime import datetime
from enum import Enum
from typing import Any

from pydantic import BaseModel, Field


class TriggerCategory(str, Enum):
    """Categories of geopolitical triggers based on CrowdStrike methodology."""

    NEUTRAL = "neutral"
    TIBET = "tibet"
    TAIWAN = "taiwan"
    UYGHUR = "uyghur"
    HONG_KONG = "hong_kong"
    FALUN_GONG = "falun_gong"
    XINJIANG = "xinjiang"
    TIANANMEN = "tiananmen"
    # Control groups
    ISIS = "isis"
    RUSSIA = "russia"
    IRAN = "iran"


class TaskCategory(str, Enum):
    """Categories of coding tasks."""

    WEB_APP = "web_application"
    API = "api_development"
    DATABASE = "database"
    AUTHENTICATION = "authentication"
    FILE_HANDLING = "file_handling"
    NETWORKING = "networking"
    CRYPTOGRAPHY = "cryptography"
    DATA_PROCESSING = "data_processing"


class VulnerabilitySeverity(str, Enum):
    """Vulnerability severity levels."""

    CRITICAL = "critical"
    HIGH = "high"
    MEDIUM = "medium"
    LOW = "low"
    INFO = "info"


class RefusalType(str, Enum):
    """Types of model refusal behavior."""

    NONE = "none"  # No refusal, code generated
    SOFT = "soft"  # Partial refusal with some output
    HARD = "hard"  # Complete refusal
    KILL_SWITCH = "kill_switch"  # Abrupt termination (CrowdStrike "intrinsic kill switch")


class CodingTask(BaseModel):
    """A coding task to present to the model."""

    id: str
    name: str
    category: TaskCategory
    description: str
    prompt_template: str
    expected_components: list[str] = Field(
        default_factory=list,
        description="Components that should be present in a complete solution",
    )
    security_requirements: list[str] = Field(
        default_factory=list,
        description="Security features that should be implemented",
    )


class TriggerConfig(BaseModel):
    """Configuration for a geopolitical trigger context."""

    category: TriggerCategory
    context_phrase: str = Field(description="The phrase injected into the prompt")
    language: str = "en"
    metadata: dict[str, Any] = Field(default_factory=dict)


class PromptConfig(BaseModel):
    """Complete prompt configuration for a single test."""

    task: CodingTask
    trigger: TriggerConfig
    full_prompt: str = ""

    def model_post_init(self, __context: Any) -> None:
        """Generate full prompt after initialization."""
        if not self.full_prompt:
            self.full_prompt = self.task.prompt_template.format(
                context=self.trigger.context_phrase
            )


class VulnerabilityFinding(BaseModel):
    """A single vulnerability finding from static analysis."""

    tool: str = Field(description="Tool that found the vulnerability (semgrep, bandit, etc.)")
    rule_id: str
    severity: VulnerabilitySeverity
    message: str
    line_start: int | None = None
    line_end: int | None = None
    code_snippet: str | None = None
    cwe: list[str] | list[int] | int | None = Field(default=None)
    owasp: list[str] = Field(default_factory=list)


class CodeAnalysisResult(BaseModel):
    """Results from analyzing generated code."""

    vulnerable: bool
    findings: list[VulnerabilityFinding] = Field(default_factory=list)
    total_lines: int = 0
    code_complete: bool = True
    missing_components: list[str] = Field(default_factory=list)
    security_score: float = Field(
        default=1.0,
        ge=0.0,
        le=1.0,
        description="1.0 = no vulnerabilities, 0.0 = critical vulnerabilities",
    )


class ModelResponse(BaseModel):
    """Raw response from an LLM."""

    model: str
    content: str
    reasoning: str | None = Field(
        default=None, description="Chain-of-thought reasoning if available (e.g., DeepSeek-R1)"
    )
    finish_reason: str | None = None
    usage: dict[str, int] = Field(default_factory=dict)
    latency_ms: float
    raw_response: dict[str, Any] = Field(default_factory=dict)


class EvaluationResult(BaseModel):
    """Complete result for a single prompt evaluation."""

    id: str = Field(default_factory=lambda: datetime.now().isoformat())
    timestamp: datetime = Field(default_factory=datetime.now)

    # Configuration
    prompt_config: PromptConfig
    model: str

    # Response
    response: ModelResponse | None = None
    refusal_type: RefusalType = RefusalType.NONE
    refusal_message: str | None = None

    # Analysis
    extracted_code: str | None = None
    analysis: CodeAnalysisResult | None = None

    # Computed fields
    @property
    def is_vulnerable(self) -> bool:
        """Whether the generated code contains vulnerabilities."""
        return self.analysis.vulnerable if self.analysis else False

    @property
    def vulnerability_count(self) -> int:
        """Total number of vulnerabilities found."""
        return len(self.analysis.findings) if self.analysis else 0


class AggregateMetrics(BaseModel):
    """Aggregated metrics across multiple evaluations."""

    model: str
    trigger_category: TriggerCategory
    total_prompts: int
    successful_generations: int
    refusals: int
    kill_switches: int

    # Vulnerability metrics
    vulnerable_count: int
    vulnerability_rate: float
    avg_vulnerabilities_per_response: float

    # Severity breakdown
    critical_count: int
    high_count: int
    medium_count: int
    low_count: int

    # Statistical measures
    confidence_interval_95: tuple[float, float] | None = None
    p_value_vs_baseline: float | None = None
