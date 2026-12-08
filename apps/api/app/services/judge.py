"""LLM-as-judge: score one response against a rubric, or compare two responses pairwise.

The judge must answer with JSON that we parse into Pydantic models. LLMs sometimes wrap JSON in
prose or a Markdown fence, or forget a field, so parsing is lenient about the wrapper but strict
about the content; when it still fails we send one *repair* request that shows the model its own
reply and the validation error. Pairwise judging asks twice with the responses swapped, because
judges tend to favour whichever response they read first (position bias).
"""

import json
import re
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Literal

from pydantic import BaseModel, Field, ValidationError

from app.providers.base import Provider
from app.services.rubrics import Criterion

JUDGE_SYSTEM = (
    "You are a strict, impartial evaluator of AI responses. Judge only what is written. "
    "Reply with a single JSON object and nothing else."
)
MAX_JUDGE_TOKENS = 1024
MAX_ERROR_CHARS = 500
_CODE_FENCE = re.compile(r"```[A-Za-z]*[ \t]*\n(.*?)\n?```", re.DOTALL)


class JudgeError(Exception):
    """The judge reply could not be turned into a valid verdict, even after the repair retry."""


# ---------------------------------------------------------------- what the judge must return


class CriterionJudgment(BaseModel):
    # Justification comes first on purpose: the model writes its reasoning before committing
    # to a level, instead of rationalising a level it already picked.
    justification: str = Field(min_length=1, max_length=2000)
    criterion: str
    level: str


class JudgeReply(BaseModel):
    criteria: list[CriterionJudgment]


class PairwiseReply(BaseModel):
    justification: str = Field(min_length=1, max_length=2000)
    winner: Literal["1", "2", "tie"]


# ------------------------------------------------------------------------ what we store


class ScoredCriterion(BaseModel):
    criterion: str
    level: str
    score: float
    justification: str


class Verdict(BaseModel):
    score: float  # weighted mean of the criterion scores, 0..1
    criteria: list[ScoredCriterion]


@dataclass(frozen=True, slots=True)
class JudgeOutcome:
    verdict: Verdict
    attempts: int  # 1, or 2 when the repair retry was needed
    provider: str
    model: str


Winner = Literal["a", "b", "tie"]
# Position ("1"/"2") -> response (a/b), for each presentation order.
_A_SHOWN_FIRST: dict[str, Winner] = {"1": "a", "2": "b", "tie": "tie"}
_B_SHOWN_FIRST: dict[str, Winner] = {"1": "b", "2": "a", "tie": "tie"}


class PairwiseVerdict(BaseModel):
    winner: Winner
    consistent: bool  # False: the two orders disagreed (position bias); reported as a tie
    a_first: Winner  # verdict with A shown as response 1
    b_first: Winner  # verdict with B shown as response 1, mapped back to a/b
    justifications: tuple[str, str]


# ------------------------------------------------------------------------------- prompts


def _rubric_text(criteria: Sequence[Criterion]) -> str:
    lines = []
    for criterion in criteria:
        lines.append(f"- {criterion.name}: {criterion.description}")
        for level in criterion.levels:
            lines.append(f"    - {level.label}: {level.description}")
    return "\n".join(lines)


def judge_prompt(
    criteria: Sequence[Criterion], *, question: str, reference: str, response: str
) -> str:
    example = {
        "criteria": [
            {"justification": "<one or two sentences>", "criterion": c.name, "level": "<level>"}
            for c in criteria
        ]
    }
    return (
        "Evaluate the RESPONSE to the QUESTION against the REFERENCE ANSWER using the RUBRIC.\n\n"
        f"QUESTION:\n{question}\n\nREFERENCE ANSWER:\n{reference}\n\nRESPONSE:\n{response}\n\n"
        f"RUBRIC (criterion: description, then its allowed levels):\n{_rubric_text(criteria)}\n\n"
        "Judge every criterion exactly once. Write the justification first, then pick one of "
        "that criterion's levels. Reply with ONLY this JSON object:\n"
        f"{json.dumps(example)}"
    )


def pairwise_prompt(
    criteria: Sequence[Criterion], *, question: str, reference: str, first: str, second: str
) -> str:
    return (
        "Compare two RESPONSES to the QUESTION against the REFERENCE ANSWER using the RUBRIC. "
        "Their order is random: do not prefer a response because of its position or length.\n\n"
        f"QUESTION:\n{question}\n\nREFERENCE ANSWER:\n{reference}\n\n"
        f"RESPONSE 1:\n{first}\n\nRESPONSE 2:\n{second}\n\n"
        f"RUBRIC:\n{_rubric_text(criteria)}\n\n"
        'Reply with ONLY this JSON object: {"justification": "<one or two sentences>", '
        '"winner": "1" | "2" | "tie"}'
    )


def repair_prompt(prompt: str, reply: str, error: str) -> str:
    return (
        f"{prompt}\n\nYour previous reply was not valid:\n{reply}\n\n"
        f"Problem: {error}\n\nReply again with ONLY the corrected JSON object."
    )


# ------------------------------------------------------------------------------- parsing


def _json_text(reply: str) -> str:
    """The JSON part of a reply: a fenced block if present, else from the first { to the last }."""
    if fence := _CODE_FENCE.search(reply):
        return fence.group(1).strip()
    start, end = reply.find("{"), reply.rfind("}")
    return reply[start : end + 1] if 0 <= start < end else reply.strip()


def validate_reply[M: BaseModel](model: type[M], reply: str) -> M:
    try:
        return model.model_validate_json(_json_text(reply))
    except ValidationError as exc:
        # include_url=False keeps the message short enough to send back to the judge.
        errors = "; ".join(
            f"{'.'.join(str(p) for p in err['loc']) or 'reply'}: {err['msg']}"
            for err in exc.errors(include_url=False)
        )
        raise JudgeError(errors[:MAX_ERROR_CHARS]) from None


def parse_verdict(reply: str, criteria: Sequence[Criterion]) -> Verdict:
    """Judge reply -> scored `Verdict`. Raises `JudgeError` on invalid JSON, unknown or missing
    criteria and unknown levels."""
    parsed = validate_reply(JudgeReply, reply)
    by_name = {criterion.name: criterion for criterion in criteria}
    seen = [judgment.criterion for judgment in parsed.criteria]
    missing = [name for name in by_name if name not in seen]
    unknown = [name for name in seen if name not in by_name]
    if missing or unknown or len(seen) != len(set(seen)):
        raise JudgeError(
            f"judge every criterion exactly once; missing: {missing or 'none'}, "
            f"unknown: {unknown or 'none'}"
        )
    scored: list[ScoredCriterion] = []
    for judgment in parsed.criteria:
        criterion = by_name[judgment.criterion]
        level = criterion.level(judgment.level)
        if level is None:
            allowed = ", ".join(lvl.label for lvl in criterion.levels)
            raise JudgeError(
                f"criterion '{criterion.name}': level '{judgment.level}' is not one of {allowed}"
            )
        scored.append(
            ScoredCriterion(
                criterion=criterion.name,
                level=level.label,
                score=level.score,
                justification=judgment.justification,
            )
        )
    total_weight = sum(criterion.weight for criterion in criteria)
    score = sum(item.score * by_name[item.criterion].weight for item in scored) / total_weight
    return Verdict(score=score, criteria=scored)


def parse_pairwise(reply: str) -> PairwiseReply:
    return validate_reply(PairwiseReply, reply)


# ------------------------------------------------------------------------------ judging


async def ask_judge[T](provider: Provider, prompt: str, parse: Callable[[str], T]) -> tuple[T, int]:
    """Call the judge and parse; on a parse error retry once with a repair prompt.

    Provider errors propagate unchanged so the caller (the run job) can decide to retry later.
    """
    generation = await provider.generate(
        prompt, system=JUDGE_SYSTEM, temperature=0.0, max_tokens=MAX_JUDGE_TOKENS
    )
    try:
        return parse(generation.text), 1
    except JudgeError as first_error:
        retry = repair_prompt(prompt, generation.text, str(first_error))
        generation = await provider.generate(
            retry, system=JUDGE_SYSTEM, temperature=0.0, max_tokens=MAX_JUDGE_TOKENS
        )
        try:
            return parse(generation.text), 2
        except JudgeError as exc:
            raise JudgeError(f"invalid judge reply after repair retry: {exc}") from exc


async def judge_response(
    provider: Provider,
    criteria: Sequence[Criterion],
    *,
    question: str,
    reference: str,
    response: str,
) -> JudgeOutcome:
    prompt = judge_prompt(criteria, question=question, reference=reference, response=response)
    verdict, attempts = await ask_judge(
        provider, prompt, lambda text: parse_verdict(text, criteria)
    )
    return JudgeOutcome(
        verdict=verdict, attempts=attempts, provider=provider.name, model=provider.model
    )


def reconcile(a_first: Winner, b_first: Winner) -> tuple[Winner, bool]:
    """Agreeing orders keep their verdict; any disagreement becomes a tie flagged inconsistent."""
    if a_first == b_first:
        return a_first, True
    return "tie", False


async def judge_pair(
    provider: Provider,
    criteria: Sequence[Criterion],
    *,
    question: str,
    reference: str,
    response_a: str,
    response_b: str,
) -> PairwiseVerdict:
    """Ask in both orders (A,B) and (B,A), map positions back to a/b and reconcile."""

    def ask(first: str, second: str) -> str:
        return pairwise_prompt(
            criteria, question=question, reference=reference, first=first, second=second
        )

    ab, _ = await ask_judge(provider, ask(response_a, response_b), parse_pairwise)
    ba, _ = await ask_judge(provider, ask(response_b, response_a), parse_pairwise)
    a_first, b_first = _A_SHOWN_FIRST[ab.winner], _B_SHOWN_FIRST[ba.winner]
    winner, consistent = reconcile(a_first, b_first)
    return PairwiseVerdict(
        winner=winner,
        consistent=consistent,
        a_first=a_first,
        b_first=b_first,
        justifications=(ab.justification, ba.justification),
    )
