from pathlib import Path
from app.cache import TTLCache
from app.gateway import LLMGateway
from app.models import AppError, IntentClassification, ProviderRequest
from app.settings import Settings
from app.telemetry import TelemetryLogger

ROUTER_PROMPT_DIR = Path(__file__).resolve().parent.parent.parent / "prompts" / "router"
ROUTER_PROMPT_VERSION = "v1"
ROUTER_TEXT_BUDGET = 400


def load_router_prompt(version: str = ROUTER_PROMPT_VERSION) -> tuple[dict[str, str], str]:
    content = (ROUTER_PROMPT_DIR / f"{version}.md").read_text(encoding="utf-8")
    _, header, body = content.split("---", 2)
    meta = {}
    for line in header.strip().splitlines():
        k, v = line.split(":", 1)
        meta[k.strip()] = v.strip().strip('"')
    return meta, body.strip()


def render_router_prompt(body: str, user_text: str) -> str:
    safe = user_text.replace("<<<", "").replace(">>>", "")[:ROUTER_TEXT_BUDGET].strip()
    return body.replace("{{ user_text }}", safe)


class IntentRouter:
    def __init__(
        self,
        settings: Settings,
        gateway: LLMGateway,
        telemetry: TelemetryLogger,
        cache_ttl_s: int | None = None,
    ) -> None:
        self.settings = settings
        self.gateway = gateway
        self.telemetry = telemetry
        self.meta, self.body = load_router_prompt()
        ttl = settings.cache_ttl_s if cache_ttl_s is None else cache_ttl_s
        self.cache = TTLCache(ttl_s=ttl)

    def classify(
        self,
        request_id: str,
        user_text: str,
        deadline: float | None = None,
    ) -> IntentClassification | None:
        cache_key = self.cache.build_key(
            model=self.settings.llm_model,
            prompt_version=f"router-{ROUTER_PROMPT_VERSION}",
            schema=self.meta["schema"],
            user_text=user_text.strip().lower(),
            temperature=float(self.meta["temperature"]),
        )
        cached = self.cache.get(cache_key)
        if cached is not None:
            return cached.model_copy(deep=True)

        prompt = render_router_prompt(self.body, user_text)
        req = ProviderRequest(
            request_id=request_id,
            system_prompt=prompt,
            user_text="Класифікуй намір наведеного вище тексту користувача за JSON-схемою.",
            model=self.settings.llm_model,
            timeout_s=min(6.0, self.settings.llm_timeout_s),
            connect_timeout_s=self.settings.connect_timeout_s,
            temperature=float(self.meta["temperature"]),
            max_tokens=int(self.meta["max_tokens"]),
            response_schema=IntentClassification.model_json_schema(),
            schema_name="intent_classification",
        )
        try:
            res = self.gateway.call(req, deadline=deadline)
            parsed = IntentClassification.model_validate_json(res.text)
            self.cache.set(cache_key, parsed.model_copy(deep=True))
            self.telemetry.log(
                request_id,
                "orchestration",
                "intent_classified",
                stage="router",
                mode=parsed.intent,
                provider_kind=res.provider_kind,
                model=res.model,
            )
            return parsed
        except (AppError, ValueError) as exc:
            err_kind = exc.kind if isinstance(exc, AppError) else "invalid_output"
            self.telemetry.log(
                request_id,
                "orchestration",
                "intent_router_fallback",
                stage="router",
                level="WARNING",
                error_kind=err_kind,
                fallback=True,
            )
            return None
