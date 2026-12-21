"""Dated comparisons. Each evaluation is one set of comparable results."""

from dataclasses import dataclass
from math import isfinite


@dataclass(frozen=True)
class Result:
    """One exact model release and optional agent, with any alternate host IDs."""

    model_version: str
    score: float | None
    agent: str | None = None
    base_ids: tuple[tuple[str, str], ...] = ()

    def __post_init__(self):
        if not isinstance(self.model_version, str) or not self.model_version.strip():
            raise ValueError("Each result needs an exact model version")
        if self.agent is not None and (
            not isinstance(self.agent, str) or not self.agent.strip()
        ):
            raise ValueError("Each agent needs a name")
        if self.score is None or type(self.score) is int:
            return
        if type(self.score) is not float or not isfinite(self.score):
            raise ValueError("Scores must be finite numbers or None")


def _comparison_field(view):
    if view == "index":
        return "scope"
    if view in ("model", "agent"):
        return "task"
    raise ValueError("Choose the model, agent, or index view")


def _comparison_name(view, task, scope, *, positional=None):
    field = _comparison_field(view)
    name, other = (scope, task) if field == "scope" else (task, scope)
    if positional is not None:
        if name is not None or other is not None:
            raise ValueError("Supply the task or scope only once")
        name = positional
    if other is not None:
        raise ValueError(f"Use only {field} in the {view} view")
    if not isinstance(name, str) or not name.strip():
        raise ValueError(f"Specify a nonempty {field} in the {view} view")
    return name


@dataclass(frozen=True, kw_only=True)
class Evaluation:
    """One set of comparable results for a work task or a composite index scope."""

    task: str | None = None
    scope: str | None = None
    benchmark: str
    version: str
    credit: str
    settings: str
    source_date: str
    source_url: str
    results: tuple[Result, ...]
    unit: str = "%"
    higher_is_better: bool = True
    view: str = "model"

    def __post_init__(self):
        _comparison_name(self.view, self.task, self.scope)
        if type(self.higher_is_better) is not bool:
            raise ValueError("Specify the score direction as True or False")
        subjects = {"agent" if row.agent else "model" for row in self.results}
        if len(subjects) > 1:
            raise ValueError("Compare models and complete agents separately")
        if self.view != "index" and subjects and self.view not in subjects:
            raise ValueError(f"Expected {self.view} results")


# The four columns in the opening comparison table, in source order.
_LAUNCH = "https://openai.com/index/introducing-gpt-6-3-astra/"
_LAUNCH_DATE = "2026-12-11"


def _launch_results(astra, opus, fable, neon):
    return (
        Result("GPT-6.3 Astra", astra),
        Result("Claude Opus 5.5", opus),
        Result("Claude Fable 5.2", fable),
        Result("Gemini 4 Neon", neon),
    )


_TERMINAL_CREDIT = "An attempt passes when all tests for the terminal task pass."
_PATCH_CREDIT = (
    "Mean patch grade. A failed blocking check or verified solution lookup earns "
    "zero. The remaining rubric awards 70 to 100 percent."
)

# Each agent configuration includes the tool and its reasoning effort.
# Scores are percentages or index points rounded to two decimal places.
_AGENT_SOURCE = "https://artificialanalysis.ai/agents/coding-agents/"
_AGENT_DATE = "2026-12-15"
_AGENT_SETTINGS = (
    "AA Coding Agent Index 2.1, three attempts per task with each agent's tools."
)


def _agent_results(codex, claude, antigravity, copilot):
    return (
        Result("GPT-6.3 Astra", codex, agent="Codex (Max)"),
        Result(
            "Claude Fable 5.2", claude, agent="Claude Code (Xhigh, Default Fallback)"
        ),
        Result("Gemini 4 Neon", antigravity, agent="Antigravity CLI (Xhigh)"),
        Result("MAI Code 2.1", copilot, agent="GitHub Copilot (Max)"),
    )


PUBLISHED = (
    Evaluation(
        task="terminal",
        benchmark="Terminal-Bench",
        version="2.1",
        credit=_TERMINAL_CREDIT,
        settings="Qwen3.8-27B model card, Terminus harness, Opus 4.6 at Max effort.",
        source_date="2026-11-07",
        source_url=(
            "https://huggingface.co/Qwen/Qwen3.8-27B/blob/"
            "37561816e66b5b9153b1b64c10968c18c1e6f4a0/README.md"
        ),
        results=(
            Result(
                "Qwen/Qwen3.8-27B",
                73.0,
                base_ids=(("Fireworks", "accounts/fireworks/models/qwen3p8-27b"),),
            ),
            Result(
                "Qwen/Qwen3.6-27B",
                63.4,
                base_ids=(("Fireworks", "accounts/fireworks/models/qwen3p6-27b"),),
            ),
            Result("Qwen3.7-Plus", 64.0),
            Result(
                "Muse Glimmer-30B",
                51.7,
                base_ids=(("Fireworks", "accounts/fireworks/models/muse-glimmer-30b"),),
            ),
            Result("Claude Opus 4.6", 78.2),
        ),
    ),
    Evaluation(
        task="terminal",
        benchmark="Terminal-Bench",
        version="4.1",
        credit=_TERMINAL_CREDIT,
        settings="OpenAI launch comparison, harness unspecified in the table.",
        source_date=_LAUNCH_DATE,
        source_url=_LAUNCH,
        results=_launch_results(67.3, 65.8, 65.8, 61.2),
    ),
    Evaluation(
        task="patches",
        benchmark="FrontierCode-AA",
        version="2.0",
        credit=_PATCH_CREDIT,
        settings="AA Stirrup, 132 tasks, three attempts each, up to 500 turns per attempt.",
        source_date=_LAUNCH_DATE,
        source_url=_LAUNCH,
        results=_launch_results(48.4, 46.9, 48.8, 44.4),
    ),
    Evaluation(
        task="migration",
        benchmark="Code Migration",
        version="1.1",
        credit="Hidden-test pass rates weighted 75% CLI and 25% COBOL.",
        settings=(
            "Launch scores match the Vals Index 2.3 subset of Code Migration "
            "1.1 with the Pi harness, 50 CLI tasks, and 10 COBOL tasks."
        ),
        source_date=_LAUNCH_DATE,
        source_url=_LAUNCH,
        results=_launch_results(89.6, 80.5, 85.8, 75.8),
    ),
    Evaluation(
        view="index",
        scope="general",
        benchmark="AA Intelligence Index",
        version="5.0.2",
        unit="points",
        credit="Equal weight for knowledge work, coding, science and general capabilities.",
        settings="Nine evaluations in OpenAI's launch comparison.",
        source_date=_LAUNCH_DATE,
        source_url=_LAUNCH,
        results=_launch_results(64.0, 59.1, 64.8, 61.5),
    ),
    Evaluation(
        view="agent",
        task="terminal",
        benchmark="Terminal-Bench",
        version="4.1",
        credit=_TERMINAL_CREDIT,
        settings=_AGENT_SETTINGS,
        source_date=_AGENT_DATE,
        source_url=_AGENT_SOURCE,
        results=_agent_results(66.16, 64.14, 65.15, 53.54),
    ),
    Evaluation(
        view="agent",
        task="patches",
        benchmark="FrontierCode-AA",
        version="2.0",
        credit=_PATCH_CREDIT,
        settings=_AGENT_SETTINGS,
        source_date=_AGENT_DATE,
        source_url=_AGENT_SOURCE,
        results=_agent_results(44.59, 49.18, 43.03, 39.22),
    ),
    Evaluation(
        view="agent",
        task="codebase-qa",
        benchmark="SWE-Atlas-QnA-AA",
        version=_AGENT_DATE,
        credit="Pass every rubric criterion and leave tracked files intact.",
        settings=_AGENT_SETTINGS + " 124 repository questions.",
        source_date=_AGENT_DATE,
        source_url=_AGENT_SOURCE,
        results=_agent_results(55.11, 62.10, 67.74, 67.74),
    ),
    Evaluation(
        view="index",
        scope="coding",
        benchmark="AA Coding Agent Index",
        version="2.1",
        unit="points",
        credit="Equal weight for patch grades, terminal tasks and codebase questions.",
        settings=_AGENT_SETTINGS,
        source_date=_AGENT_DATE,
        source_url=_AGENT_SOURCE,
        results=_agent_results(55.29, 58.47, 58.64, 53.50),
    ),
)
