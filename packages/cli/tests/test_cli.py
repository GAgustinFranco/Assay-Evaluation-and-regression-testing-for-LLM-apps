"""End-to-end CLI behaviour against the in-memory API (no network, no LLM calls)."""

from pathlib import Path

import pytest

from assay_cli.cli import EXIT_ERROR, EXIT_OK, EXIT_REGRESSION, main
from assay_cli.client import ApiError, AssayClient
from tests.fake_api import KEY, FakeAssay, metric

ENV = {"ASSAY_API_URL": "http://assay.test", "ASSAY_API_KEY": KEY}
RUN = ["run", "--dataset", "ds1", "--prompt", "pr1", "--poll-interval", "0"]


def _main(fake: FakeAssay, *args: str, env: dict[str, str] | None = None) -> int:
    return main([*RUN, *args], env=env or ENV, transport=fake.transport())


def test_passing_gate_writes_report_and_github_outputs(tmp_path: Path) -> None:
    fake = FakeAssay(comparison=[metric("judge_score", 0.7, 0.75, (-0.01, 0.1))])
    report, output, summary = tmp_path / "r.md", tmp_path / "out", tmp_path / "summary"
    env = {
        **ENV,
        "GITHUB_HEAD_REF": "feat/x",
        "GITHUB_REF_NAME": "17/merge",
        "GITHUB_OUTPUT": str(output),
        "GITHUB_STEP_SUMMARY": str(summary),
    }

    code = _main(fake, "--repetitions", "3", "--report", str(report), env=env)

    assert code == EXIT_OK
    assert fake.started == [
        {
            "dataset_id": "ds1",
            "prompt_id": "pr1",
            "temperature": 0.0,
            "repetitions": 3,
            "git_ref": "feat/x",  # the PR branch, not the merge ref
        }
    ]
    assert "gate passed" in report.read_text(encoding="utf-8")
    assert summary.read_text(encoding="utf-8") == report.read_text(encoding="utf-8")
    assert output.read_text(encoding="utf-8").splitlines() == [
        "verdict=passed",
        "run_id=cand-run-0001",
        "baseline_run_id=base-run-0001",
    ]


def test_regression_exits_non_zero(tmp_path: Path) -> None:
    fake = FakeAssay(comparison=[metric("checks_pass_rate", 0.9, 0.5, (-0.6, -0.2))])
    report = tmp_path / "r.md"
    assert _main(fake, "--threshold", "0.1", "--report", str(report)) == EXIT_REGRESSION
    assert "❌ regression" in report.read_text(encoding="utf-8")
    # A looser threshold lets the same drop through.
    fake = FakeAssay(comparison=[metric("checks_pass_rate", 0.9, 0.5, (-0.6, -0.2))])
    assert _main(fake, "--threshold", "0.5") == EXIT_OK


def test_missing_baseline_passes_unless_required() -> None:
    assert _main(FakeAssay(baseline_id=None)) == EXIT_OK
    assert _main(FakeAssay(baseline_id=None), "--require-baseline") == EXIT_REGRESSION


def test_failed_run_and_timeout_are_errors(tmp_path: Path) -> None:
    report = tmp_path / "r.md"
    assert _main(FakeAssay(final_status="failed"), "--report", str(report)) == EXIT_ERROR
    assert "provider exploded" in report.read_text(encoding="utf-8")
    assert _main(FakeAssay(polls_until_done=10**6), "--timeout", "0") == EXIT_ERROR


def test_configuration_and_auth_errors(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(RUN, env={"ASSAY_API_URL": "http://x"}) == EXIT_ERROR
    assert "ASSAY_API_KEY" in capsys.readouterr().err
    bad_key = {**ENV, "ASSAY_API_KEY": "wrong"}
    assert main(["whoami"], env=bad_key, transport=FakeAssay().transport()) == EXIT_ERROR
    assert "401" in capsys.readouterr().err
    with pytest.raises(SystemExit):
        main([*RUN, "--metrics", "latency_ms"], env=ENV)  # not a gateable metric


def test_whoami() -> None:
    assert main(["whoami"], env=ENV, transport=FakeAssay().transport()) == EXIT_OK


def test_client_retries_transient_errors_with_backoff() -> None:
    fake = FakeAssay(fail_first={"/ci/whoami": 2})
    sleeps: list[float] = []
    with AssayClient(
        "http://assay.test", KEY, transport=fake.transport(), sleep=sleeps.append
    ) as client:
        assert client.whoami()["project_name"] == "Demo"
    assert sleeps == [1.0, 2.0]

    fake = FakeAssay(fail_first={"/ci/whoami": 9})
    with (
        AssayClient(
            "http://assay.test", KEY, transport=fake.transport(), sleep=sleeps.append
        ) as client,
        pytest.raises(ApiError) as error,
    ):
        client.whoami()
    assert error.value.status_code == 503
    assert fake.requests.count("GET /ci/whoami") == 4
