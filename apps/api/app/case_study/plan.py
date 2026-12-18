"""What the case study runs: model presets, the run matrix and the comparisons to report.

Matrix (2 models x 2 prompts, plus RAG and a calibration run):
- 4 "no RAG" runs: model A/B x prompt baseline/concise, judged with rubric v2;
- 2 RAG runs: model A/B with the baseline prompt over the knowledge base, rubric v2 + RAG metrics;
- 2 RAG + router runs (T26): the same, but questions the knowledge base does not cover go to the
  bare model; the plain RAG runs stay as the "before";
- 1 calibration run: model A, baseline prompt, judged with rubric v1, so human labels can measure
  judge agreement for both rubric versions.
"""

from dataclasses import dataclass
from typing import Literal, get_args

from app.core.config import ProviderName
from app.models import RunTarget

Subset = Literal["all", "kb", "general"]


@dataclass(frozen=True)
class ModelRef:
    provider: ProviderName
    model: str

    @classmethod
    def parse(cls, text: str) -> "ModelRef":
        """'provider:model'. Only the first colon splits, so 'ollama:llama3.2:3b' works."""
        provider, sep, model = text.partition(":")
        if not sep or not model:
            raise ValueError(f"expected 'provider:model', got {text!r}")
        if provider not in get_args(ProviderName):
            raise ValueError(f"unknown provider {provider!r}")
        return cls(provider, model)  # type: ignore[arg-type]  # checked against ProviderName

    def __str__(self) -> str:
        return f"{self.provider}:{self.model}"


@dataclass(frozen=True)
class Preset:
    models: tuple[ModelRef, ModelRef]
    judge: ModelRef
    # RAG router threshold (top cosine similarity), measured with `route-scores` for the preset's
    # embedding model; None = not calibrated yet, so the router runs refuse to start.
    route_threshold: float | None = None


# Free tiers or local models only. Model names change: check them before a real run.
PRESETS: dict[str, Preset] = {
    "fake": Preset(
        models=(ModelRef("fake", "fake-small"), ModelRef("fake", "fake-large")),
        judge=ModelRef("fake", "fake-judge"),
        # Fake vectors are random hashes: routing is arbitrary offline (pipeline demo only).
        route_threshold=0.5,
    ),
    "ollama": Preset(
        models=(ModelRef("ollama", "llama3.2:3b"), ModelRef("ollama", "qwen2.5:3b")),
        judge=ModelRef("ollama", "qwen2.5:7b"),
    ),
    # Google AI Studio free tier (2026-12): Gemma 4 has 14.4K requests/day, Flash Lite 500.
    "gemini": Preset(
        models=(
            ModelRef("gemini", "gemma-4-26b-a4b-it"),
            ModelRef("gemini", "gemini-3.1-flash-lite"),
        ),
        judge=ModelRef("gemini", "gemma-4-31b-it"),
        # `route-scores` with gemini-embedding-001 (2026-12-16): held-out KB questions 0.73-0.83,
        # general ones 0.43-0.51; the midpoint of the gap, rounded.
        route_threshold=0.62,
    ),
    "groq": Preset(
        models=(ModelRef("groq", "llama-3.1-8b-instant"), ModelRef("groq", "openai/gpt-oss-20b")),
        judge=ModelRef("groq", "llama-3.3-70b-versatile"),
    ),
}


@dataclass(frozen=True)
class Config:
    preset: str
    models: tuple[ModelRef, ModelRef]
    judge: ModelRef
    repetitions: int = 3
    calibration_repetitions: int = 1
    temperature: float = 0.7
    max_tokens: int = 300
    limit: int | None = None  # evenly spaced subset of the cases, for a quick smoke run
    route_threshold: float | None = None  # the router slots' threshold

    @property
    def offline(self) -> bool:
        """Any fake model: the numbers test the pipeline, they are not findings."""
        return any(ref.provider == "fake" for ref in (*self.models, self.judge))

    @property
    def project_name(self) -> str:
        return "Case study (offline demo)" if self.offline else "Case study"

    @property
    def dataset_name(self) -> str:
        return "larkspur-support" if self.limit is None else f"larkspur-support-{self.limit}"


@dataclass(frozen=True)
class RunSlot:
    key: str
    label: str
    model_label: str  # "A" or "B"
    model: ModelRef
    prompt: str  # a key of data.PROMPTS
    target: RunTarget
    rubric: Literal["v1", "v2"]
    repetitions: int
    router: bool = False  # RAG + router (T26)
    route_threshold: float | None = None  # the router's threshold; None outside router slots

    @property
    def tag(self) -> str:
        """Stored in `Run.git_ref`, the free-form label runs already have, to find it again."""
        return f"case-study:{self.key}"


def run_slots(config: Config) -> list[RunSlot]:
    slots = []
    for name, ref in zip(("A", "B"), config.models, strict=True):
        for prompt in ("baseline", "concise"):
            slots.append(
                RunSlot(
                    key=f"llm-{name.lower()}-{prompt}",
                    label=f"Model {name} · {prompt} prompt · no RAG",
                    model_label=name,
                    model=ref,
                    prompt=prompt,
                    target=RunTarget.LLM,
                    rubric="v2",
                    repetitions=config.repetitions,
                )
            )
        slots.append(
            RunSlot(
                key=f"rag-{name.lower()}-baseline",
                label=f"Model {name} · baseline prompt · RAG",
                model_label=name,
                model=ref,
                prompt="baseline",
                target=RunTarget.RAG,
                rubric="v2",
                repetitions=config.repetitions,
            )
        )
    for name, ref in zip(("A", "B"), config.models, strict=True):
        slots.append(
            RunSlot(
                key=f"rag-{name.lower()}-router",
                label=f"Model {name} · baseline prompt · RAG + router",
                model_label=name,
                model=ref,
                prompt="baseline",
                target=RunTarget.RAG,
                rubric="v2",
                repetitions=config.repetitions,
                router=True,
                route_threshold=config.route_threshold,
            )
        )
    slots.append(
        RunSlot(
            key="calibration-a-v1",
            label="Model A · baseline prompt · no RAG · rubric v1 (calibration)",
            model_label="A",
            model=config.models[0],
            prompt="baseline",
            target=RunTarget.LLM,
            rubric="v1",
            repetitions=config.calibration_repetitions,
        )
    )
    return slots


@dataclass(frozen=True)
class ComparisonSpec:
    key: str
    question: str
    baseline: str  # slot keys
    candidate: str
    subset: Subset = "all"


COMPARISONS: tuple[ComparisonSpec, ...] = (
    ComparisonSpec("prompt-a", "Concise vs baseline prompt (model A)", "llm-a-baseline",
                   "llm-a-concise"),
    ComparisonSpec("prompt-b", "Concise vs baseline prompt (model B)", "llm-b-baseline",
                   "llm-b-concise"),
    ComparisonSpec("model-baseline", "Model B vs model A (baseline prompt)", "llm-a-baseline",
                   "llm-b-baseline"),
    ComparisonSpec("model-concise", "Model B vs model A (concise prompt)", "llm-a-concise",
                   "llm-b-concise"),
    ComparisonSpec("rag-a-kb", "RAG vs no RAG, knowledge-base questions (model A)",
                   "llm-a-baseline", "rag-a-baseline", "kb"),
    ComparisonSpec("rag-a-general", "RAG vs no RAG, general questions (model A)",
                   "llm-a-baseline", "rag-a-baseline", "general"),
    ComparisonSpec("rag-b-kb", "RAG vs no RAG, knowledge-base questions (model B)",
                   "llm-b-baseline", "rag-b-baseline", "kb"),
    ComparisonSpec("rag-b-general", "RAG vs no RAG, general questions (model B)",
                   "llm-b-baseline", "rag-b-baseline", "general"),
    ComparisonSpec("router-a-rag-kb", "RAG + router vs plain RAG, knowledge-base questions "
                   "(model A)", "rag-a-baseline", "rag-a-router", "kb"),
    ComparisonSpec("router-a-rag-general", "RAG + router vs plain RAG, general questions "
                   "(model A)", "rag-a-baseline", "rag-a-router", "general"),
    ComparisonSpec("router-a-llm-kb", "RAG + router vs no RAG, knowledge-base questions "
                   "(model A)", "llm-a-baseline", "rag-a-router", "kb"),
    ComparisonSpec("router-a-llm-general", "RAG + router vs no RAG, general questions (model A)",
                   "llm-a-baseline", "rag-a-router", "general"),
    ComparisonSpec("router-b-rag-kb", "RAG + router vs plain RAG, knowledge-base questions "
                   "(model B)", "rag-b-baseline", "rag-b-router", "kb"),
    ComparisonSpec("router-b-rag-general", "RAG + router vs plain RAG, general questions "
                   "(model B)", "rag-b-baseline", "rag-b-router", "general"),
    ComparisonSpec("router-b-llm-kb", "RAG + router vs no RAG, knowledge-base questions "
                   "(model B)", "llm-b-baseline", "rag-b-router", "kb"),
    ComparisonSpec("router-b-llm-general", "RAG + router vs no RAG, general questions (model B)",
                   "llm-b-baseline", "rag-b-router", "general"),
)  # fmt: skip

COMPARED_METRICS = ("judge_score", "checks_pass_rate", "latency_ms", "cost_usd")
