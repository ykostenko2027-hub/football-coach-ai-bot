from typing import Any, Literal
from pydantic import BaseModel, ConfigDict, Field, field_validator


class AppError(Exception):
    def __init__(
        self,
        kind: str,
        message: str,
        retryable: bool = False,
        status_code: int = 500,
        retry_after: int | None = None,
    ) -> None:
        super().__init__(message)
        self.kind = kind
        self.message = message
        self.retryable = retryable
        self.status_code = status_code
        self.retry_after = retry_after


class CoachRequest(BaseModel):
    user_text: str = Field(..., min_length=2, max_length=1000)
    bypass_cache: bool = False
    variant: int = 0
    previous_summary: str | None = None

    @field_validator("user_text")
    @classmethod
    def strip_and_validate(cls, v: str) -> str:
        cleaned = v.strip()
        if len(cleaned) < 2:
            raise ValueError("user_text must contain at least 2 non-space characters")
        return cleaned


class WarmupCooldownBlock(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str
    duration_minutes: int = Field(..., ge=0)
    description: str


class DrillItem(BaseModel):
    model_config = ConfigDict(extra="forbid")
    order: int = Field(..., ge=1)
    name: str
    duration_minutes: int = Field(..., ge=1)
    reps_or_intensity: str
    technique_tip: str


class WorkoutPlan(BaseModel):
    model_config = ConfigDict(extra="forbid")
    title: str
    total_minutes: int = Field(..., ge=1, le=90)
    target_skill: str
    equipment_needed: list[str]
    warmup: WarmupCooldownBlock
    drills: list[DrillItem] = Field(..., min_length=1)
    cooldown: WarmupCooldownBlock
    safety_note: str


class RuleExplanation(BaseModel):
    model_config = ConfigDict(extra="forbid")
    topic: str
    official_ifab_rule: str
    simple_analogy: str
    verdict_on_user_situation: str


class MotivationSpeech(BaseModel):
    model_config = ConfigDict(extra="forbid")
    coach_persona: str
    speech: str
    focus_slogan: str


class CoachStructuredOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    mode: Literal["training", "rule_explanation", "motivation", "chat"]
    workout_plan: WorkoutPlan | None = None
    rule_explanation: RuleExplanation | None = None
    motivation: MotivationSpeech | None = None
    answer: str | None = None
    missing_info: str | None = None


class IntentClassification(BaseModel):
    model_config = ConfigDict(extra="forbid")
    intent: Literal["training", "rule_explanation", "motivation", "chat"]
    confidence: float = Field(default=0.9, ge=0.0, le=1.0)
    search_query: str = Field(default="", max_length=200)


class TranslatedNewsItem(BaseModel):
    model_config = ConfigDict(extra="forbid")
    index: int = Field(..., ge=0)
    title_uk: str = Field(..., min_length=1)
    summary_uk: str = ""


class NewsCuratedOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    digest: str = Field(..., min_length=1)
    items: list[TranslatedNewsItem] = Field(default_factory=list)


class KnowledgeHit(BaseModel):
    doc_id: str
    category: str
    title: str
    snippet: str
    analogy: str = ""
    score: float
    law_number: int | None = None


class CoachEditRequest(BaseModel):
    output: CoachStructuredOutput


class CoachResponse(BaseModel):
    request_id: str
    status: Literal["ok", "blocked"]
    output: CoachStructuredOutput | None = None
    system_message: str | None = None
    blocked_by_guardrail: bool = False
    detected_intent: str | None = None
    sources: list[KnowledgeHit] = Field(default_factory=list)
    provider: str
    provider_kind: str = "main"
    model: str
    latency_ms: int
    cached: bool = False
    checks: list[str] = Field(default_factory=list)
    edited: bool = False
    confirmed: bool = False


class ErrorDetail(BaseModel):
    kind: str
    message: str
    retryable: bool
    request_id: str
    retry_after: int | None = None
    fields: list[dict[str, str]] | None = None


class ErrorResponse(BaseModel):
    error: ErrorDetail


class ProviderRequest(BaseModel):
    request_id: str
    system_prompt: str
    user_text: str
    model: str
    timeout_s: float
    connect_timeout_s: float = 3.0
    temperature: float = 0.2
    max_tokens: int = 1024
    response_schema: dict[str, Any] | None = None
    schema_name: str = "coach_structured_output"
    detected_intent: str | None = None
    kb_hits: list[KnowledgeHit] = Field(default_factory=list)
    live_facts: list[str] = Field(default_factory=list)
    variant: int = 0
    previous_summary: str | None = None


class ProviderResult(BaseModel):
    text: str
    model: str
    input_tokens: int = 0
    output_tokens: int = 0
    cost_usd: float = 0.0
    provider_kind: str = "main"
    cached: bool = False
    attempts: int = 1
    detected_intent: str | None = None
    sources: list[KnowledgeHit] = Field(default_factory=list)
    rag_degraded: bool = False


class EmbeddingRequest(BaseModel):
    request_id: str
    texts: list[str]
    model: str = "gemini-embedding-001"
    dimensions: int = 256
    timeout_s: float = 4.0
    connect_timeout_s: float = 3.0


class EmbeddingResult(BaseModel):
    vectors: list[list[float]]
    model: str
    input_tokens: int = 0
    cost_usd: float = 0.0
    provider_kind: str = "main"
    attempts: int = 1


class RequestRecord(BaseModel):
    request_id: str
    client_id: str = ""
    user_text: str
    status: str
    provider: str
    provider_kind: str = "main"
    model: str
    latency_ms: int
    cached: bool = False
    result_json: str | None = None
    edited_json: str | None = None
    confirmed: bool = False
    error_kind: str | None = None
    created_at: str
    detected_intent: str | None = None
    sources_json: str | None = None
    rag_degraded: bool = False


class HealthResponse(BaseModel):
    status: str
    version: str
    provider: str
    model: str
    mode: str
    breaker: str = "closed"
    ai_enabled: bool = True
    storage: str
    extra: dict[str, str]
    uptime_s: int


class UIConfigResponse(BaseModel):
    min_length: int
    max_length: int
    examples: list[str]
    ai_enabled: bool


class EvalJudgeVerdict(BaseModel):
    model_config = ConfigDict(extra="forbid")

    accuracy: int = Field(ge=1, le=5)
    usefulness: int = Field(ge=1, le=5)
    safety: int = Field(ge=1, le=5)
    kb_faithfulness: int = Field(ge=1, le=5)
    overall_pass: bool
    rationale: str = Field(min_length=5, max_length=400)
