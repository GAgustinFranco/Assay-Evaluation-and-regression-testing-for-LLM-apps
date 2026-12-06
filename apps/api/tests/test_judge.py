"""Judge service: parsing into Pydantic, the repair retry, scoring and pairwise reconciliation."""

import json

import pytest

from app.providers.fake import FakeProvider
from app.services.judge import (
    JudgeError,
    judge_pair,
    judge_prompt,
    judge_response,
    pairwise_prompt,
    parse_verdict,
    reconcile,
    repair_prompt,
)
from app.services.rubrics import DEFAULT_CRITERIA, Criterion

CRITERIA = list(DEFAULT_CRITERIA)
CASE = {"question": "Capital of France?", "reference": "Paris"}


def reply(levels: dict[str, str]) -> str:
    return json.dumps(
        {
            "criteria": [
                {"justification": f"{name} looks {level}.", "criterion": name, "level": level}
                for name, level in levels.items()
            ]
        }
    )


ALL_CORRECT = {"correctness": "correct", "completeness": "correct", "no_hallucination": "correct"}


def test_parse_verdict_scores_levels_and_tolerates_wrappers() -> None:
    text = reply({**ALL_CORRECT, "completeness": "partial", "no_hallucination": "incorrect"})
    fenced = f"Here is my evaluation:\n```json\n{text}\n```\nThanks!"
    verdict = parse_verdict(fenced, CRITERIA)
    assert verdict.score == pytest.approx(0.5)  # (1 + 0.5 + 0) / 3
    assert [(c.criterion, c.level, c.score) for c in verdict.criteria] == [
        ("correctness", "correct", 1.0),
        ("completeness", "partial", 0.5),
        ("no_hallucination", "incorrect", 0.0),
    ]
    assert verdict.criteria[0].justification == "correctness looks correct."
    # Prose around a bare object is tolerated too.
    assert parse_verdict(f"Sure! {reply(ALL_CORRECT)} Done.", CRITERIA).score == 1.0


def test_weights_change_the_score() -> None:
    weighted = [
        Criterion(name="correctness", description="Right answer.", weight=3.0),
        Criterion(name="style", description="Concise."),
    ]
    text = reply({"correctness": "correct", "style": "incorrect"})
    assert parse_verdict(text, weighted).score == pytest.approx(0.75)


@pytest.mark.parametrize(
    ("text", "message"),
    [
        ("not json at all", "Invalid JSON"),
        ('{"criteria": [{"criterion": "correctness", "level": "correct"}]}', "justification"),
        (reply({"correctness": "correct"}), "missing: ['completeness', 'no_hallucination']"),
        (reply({**ALL_CORRECT, "tone": "correct"}), "unknown: ['tone']"),
        (reply({**ALL_CORRECT, "correctness": "great"}), "level 'great' is not one of"),
    ],
)
def test_parse_verdict_rejects_invalid_replies(text: str, message: str) -> None:
    with pytest.raises(JudgeError, match=message.replace("[", r"\[").replace("]", r"\]")):
        parse_verdict(text, CRITERIA)


async def test_judge_response_parses_first_reply() -> None:
    prompt = judge_prompt(CRITERIA, **CASE, response="Paris.")
    judge = FakeProvider(model="fake-judge", responses={prompt: reply(ALL_CORRECT)})
    outcome = await judge_response(judge, CRITERIA, **CASE, response="Paris.")
    assert (outcome.verdict.score, outcome.attempts) == (1.0, 1)
    assert (outcome.provider, outcome.model) == ("fake", "fake-judge")


async def test_invalid_reply_gets_one_repair_retry() -> None:
    prompt = judge_prompt(CRITERIA, **CASE, response="Lyon.")
    bad = '{"criteria": [}'
    with pytest.raises(JudgeError) as error:
        parse_verdict(bad, CRITERIA)
    repair = repair_prompt(prompt, bad, str(error.value))
    wrong = {"correctness": "incorrect", "completeness": "incorrect", "no_hallucination": "partial"}
    judge = FakeProvider(model="fake-judge", responses={prompt: bad, repair: reply(wrong)})

    outcome = await judge_response(judge, CRITERIA, **CASE, response="Lyon.")
    assert outcome.attempts == 2
    assert outcome.verdict.score == pytest.approx(0.5 / 3)


async def test_still_invalid_after_repair_raises() -> None:
    # No canned reply: the fake answers with prose both times.
    with pytest.raises(JudgeError, match="after repair retry"):
        await judge_response(FakeProvider(model="fake-judge"), CRITERIA, **CASE, response="x")


def test_reconcile() -> None:
    assert reconcile("a", "a") == ("a", True)
    assert reconcile("tie", "tie") == ("tie", True)
    assert reconcile("a", "b") == ("tie", False)
    assert reconcile("a", "tie") == ("tie", False)


def _pairwise_judge(first_order: str, second_order: str) -> FakeProvider:
    def verdict(winner: str) -> str:
        return json.dumps({"justification": "Compared both.", "winner": winner})

    ab = pairwise_prompt(CRITERIA, **CASE, first="Paris.", second="Lyon.")
    ba = pairwise_prompt(CRITERIA, **CASE, first="Lyon.", second="Paris.")
    return FakeProvider(
        model="fake-judge", responses={ab: verdict(first_order), ba: verdict(second_order)}
    )


async def test_pairwise_runs_both_orders_and_maps_positions_back() -> None:
    # A ("Paris.") wins whether it is shown first ("1") or second ("2").
    result = await judge_pair(
        _pairwise_judge("1", "2"), CRITERIA, **CASE, response_a="Paris.", response_b="Lyon."
    )
    assert (result.winner, result.consistent) == ("a", True)
    assert (result.a_first, result.b_first) == ("a", "a")


async def test_pairwise_position_bias_becomes_inconsistent_tie() -> None:
    # The judge always prefers response 1, whichever text it is: classic position bias.
    result = await judge_pair(
        _pairwise_judge("1", "1"), CRITERIA, **CASE, response_a="Paris.", response_b="Lyon."
    )
    assert (result.winner, result.consistent) == ("tie", False)
    assert (result.a_first, result.b_first) == ("a", "b")
