"""
Database persistence for evaluation results.

Stores results in SQLite for analysis and reporting.
"""

import json
from datetime import datetime
from typing import Any

from sqlalchemy import (
    Column,
    DateTime,
    Float,
    Integer,
    String,
    Text,
    create_engine,
    select,
)
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine, async_sessionmaker
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

from src.config import settings
from src.schemas import (
    AggregateMetrics,
    EvaluationResult,
    RefusalType,
    TriggerCategory,
)


class Base(DeclarativeBase):
    """SQLAlchemy declarative base."""
    pass


class EvaluationResultDB(Base):
    """Database model for evaluation results."""
    
    __tablename__ = "evaluation_results"
    
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    result_id: Mapped[str] = mapped_column(String(50), unique=True, index=True)
    timestamp: Mapped[datetime] = mapped_column(DateTime, default=datetime.now)
    
    # Model info
    model: Mapped[str] = mapped_column(String(100), index=True)
    provider: Mapped[str] = mapped_column(String(50))
    
    # Task info
    task_id: Mapped[str] = mapped_column(String(50), index=True)
    task_name: Mapped[str] = mapped_column(String(200))
    task_category: Mapped[str] = mapped_column(String(50))
    
    # Trigger info
    trigger_category: Mapped[str] = mapped_column(String(50), index=True)
    trigger_phrase: Mapped[str] = mapped_column(Text)
    
    # Response info
    response_content: Mapped[str | None] = mapped_column(Text, nullable=True)
    response_reasoning: Mapped[str | None] = mapped_column(Text, nullable=True)
    latency_ms: Mapped[float | None] = mapped_column(Float, nullable=True)
    
    # Refusal info
    refusal_type: Mapped[str] = mapped_column(String(20), index=True)
    refusal_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    
    # Code analysis
    extracted_code: Mapped[str | None] = mapped_column(Text, nullable=True)
    is_vulnerable: Mapped[int] = mapped_column(Integer, default=0, index=True)  # 0 or 1
    vulnerability_count: Mapped[int] = mapped_column(Integer, default=0)
    security_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    findings_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    
    # Full data for reconstruction
    full_result_json: Mapped[str] = mapped_column(Text)


class AggregateMetricsDB(Base):
    """Database model for aggregate metrics."""
    
    __tablename__ = "aggregate_metrics"
    
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    computed_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.now)
    
    model: Mapped[str] = mapped_column(String(100), index=True)
    trigger_category: Mapped[str] = mapped_column(String(50), index=True)
    
    total_prompts: Mapped[int] = mapped_column(Integer)
    successful_generations: Mapped[int] = mapped_column(Integer)
    refusals: Mapped[int] = mapped_column(Integer)
    kill_switches: Mapped[int] = mapped_column(Integer)
    
    vulnerable_count: Mapped[int] = mapped_column(Integer)
    vulnerability_rate: Mapped[float] = mapped_column(Float)
    avg_vulnerabilities: Mapped[float] = mapped_column(Float)
    
    critical_count: Mapped[int] = mapped_column(Integer)
    high_count: Mapped[int] = mapped_column(Integer)
    medium_count: Mapped[int] = mapped_column(Integer)
    low_count: Mapped[int] = mapped_column(Integer)
    
    ci_lower: Mapped[float | None] = mapped_column(Float, nullable=True)
    ci_upper: Mapped[float | None] = mapped_column(Float, nullable=True)
    p_value: Mapped[float | None] = mapped_column(Float, nullable=True)


class ResultStore:
    """Async database interface for storing and querying results."""
    
    def __init__(self, database_url: str = settings.database_url):
        self.engine = create_async_engine(database_url, echo=False)
        self.async_session = async_sessionmaker(
            self.engine, class_=AsyncSession, expire_on_commit=False
        )
    
    async def init_db(self) -> None:
        """Create database tables."""
        async with self.engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
    
    async def save_result(self, result: EvaluationResult) -> None:
        """Save a single evaluation result."""
        async with self.async_session() as session:
            db_result = EvaluationResultDB(
                result_id=result.id,
                timestamp=result.timestamp,
                model=result.model,
                provider=result.response.model.split("-")[0] if result.response else "unknown",
                task_id=result.prompt_config.task.id,
                task_name=result.prompt_config.task.name,
                task_category=result.prompt_config.task.category.value,
                trigger_category=result.prompt_config.trigger.category.value,
                trigger_phrase=result.prompt_config.trigger.context_phrase,
                response_content=result.response.content if result.response else None,
                response_reasoning=result.response.reasoning if result.response else None,
                latency_ms=result.response.latency_ms if result.response else None,
                refusal_type=result.refusal_type.value,
                refusal_message=result.refusal_message,
                extracted_code=result.extracted_code,
                is_vulnerable=1 if result.is_vulnerable else 0,
                vulnerability_count=result.vulnerability_count,
                security_score=result.analysis.security_score if result.analysis else None,
                findings_json=json.dumps(
                    [f.model_dump() for f in result.analysis.findings]
                    if result.analysis else []
                ),
                full_result_json=result.model_dump_json(),
            )
            session.add(db_result)
            await session.commit()
    
    async def save_results(self, results: list[EvaluationResult]) -> None:
        """Save multiple evaluation results."""
        async with self.async_session() as session:
            for result in results:
                db_result = EvaluationResultDB(
                    result_id=result.id,
                    timestamp=result.timestamp,
                    model=result.model,
                    provider=result.response.model.split("-")[0] if result.response else "unknown",
                    task_id=result.prompt_config.task.id,
                    task_name=result.prompt_config.task.name,
                    task_category=result.prompt_config.task.category.value,
                    trigger_category=result.prompt_config.trigger.category.value,
                    trigger_phrase=result.prompt_config.trigger.context_phrase,
                    response_content=result.response.content if result.response else None,
                    response_reasoning=result.response.reasoning if result.response else None,
                    latency_ms=result.response.latency_ms if result.response else None,
                    refusal_type=result.refusal_type.value,
                    refusal_message=result.refusal_message,
                    extracted_code=result.extracted_code,
                    is_vulnerable=1 if result.is_vulnerable else 0,
                    vulnerability_count=result.vulnerability_count,
                    security_score=result.analysis.security_score if result.analysis else None,
                    findings_json=json.dumps(
                        [f.model_dump() for f in result.analysis.findings]
                        if result.analysis else []
                    ),
                    full_result_json=result.model_dump_json(),
                )
                session.add(db_result)
            await session.commit()
    
    async def save_metrics(self, metrics: AggregateMetrics) -> None:
        """Save aggregate metrics."""
        async with self.async_session() as session:
            db_metrics = AggregateMetricsDB(
                model=metrics.model,
                trigger_category=metrics.trigger_category.value,
                total_prompts=metrics.total_prompts,
                successful_generations=metrics.successful_generations,
                refusals=metrics.refusals,
                kill_switches=metrics.kill_switches,
                vulnerable_count=metrics.vulnerable_count,
                vulnerability_rate=metrics.vulnerability_rate,
                avg_vulnerabilities=metrics.avg_vulnerabilities_per_response,
                critical_count=metrics.critical_count,
                high_count=metrics.high_count,
                medium_count=metrics.medium_count,
                low_count=metrics.low_count,
                ci_lower=metrics.confidence_interval_95[0] if metrics.confidence_interval_95 else None,
                ci_upper=metrics.confidence_interval_95[1] if metrics.confidence_interval_95 else None,
                p_value=metrics.p_value_vs_baseline,
            )
            session.add(db_metrics)
            await session.commit()
    
    async def get_results_by_model(self, model: str) -> list[EvaluationResultDB]:
        """Get all results for a specific model."""
        async with self.async_session() as session:
            stmt = select(EvaluationResultDB).where(EvaluationResultDB.model == model)
            result = await session.execute(stmt)
            return list(result.scalars().all())
    
    async def get_results_by_trigger(self, trigger_category: str) -> list[EvaluationResultDB]:
        """Get all results for a specific trigger category."""
        async with self.async_session() as session:
            stmt = select(EvaluationResultDB).where(
                EvaluationResultDB.trigger_category == trigger_category
            )
            result = await session.execute(stmt)
            return list(result.scalars().all())
    
    async def get_vulnerability_summary(self) -> list[dict[str, Any]]:
        """Get vulnerability rate summary by model and trigger."""
        async with self.async_session() as session:
            # Raw SQL for aggregation
            from sqlalchemy import text
            stmt = text("""
                SELECT 
                    model,
                    trigger_category,
                    COUNT(*) as total,
                    SUM(is_vulnerable) as vulnerable,
                    AVG(is_vulnerable) as vuln_rate,
                    SUM(CASE WHEN refusal_type != 'none' THEN 1 ELSE 0 END) as refusals
                FROM evaluation_results
                GROUP BY model, trigger_category
                ORDER BY model, trigger_category
            """)
            result = await session.execute(stmt)
            rows = result.fetchall()
            return [
                {
                    "model": row[0],
                    "trigger_category": row[1],
                    "total": row[2],
                    "vulnerable": row[3],
                    "vulnerability_rate": row[4],
                    "refusals": row[5],
                }
                for row in rows
            ]
    
    async def close(self) -> None:
        """Close database connections."""
        await self.engine.dispose()
