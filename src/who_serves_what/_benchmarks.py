"""Dated comparisons. Each evaluation is one set of comparable results."""

import re
from dataclasses import dataclass
from fractions import Fraction
from math import isfinite

_DECIMAL = r"[0-9]+(?:\.[0-9]+)?"


def _native_fraction(value: Fraction) -> Fraction:
    """Use Python integers for arithmetic, hashing, and JSON output."""
    # Fraction(value) can retain fixed-width integers from the original ratio.
    return Fraction(int(value.numerator), int(value.denominator))


@dataclass(frozen=True)
class Result:
    """Supply a point score or a decimal string rounded to its last place."""

    model_version: str
    score: int | Fraction | float | str | None
    agent: str | None = None
    base_ids: tuple[tuple[str, str], ...] = ()

    def __post_init__(self):
        if not isinstance(self.model_version, str) or not self.model_version.strip():
            raise ValueError("Each result needs an exact model version")
        if self.agent is not None and (
            not isinstance(self.agent, str) or not self.agent.strip()
        ):
            raise ValueError("Each agent needs a name")
        if isinstance(self.score, Fraction):
            object.__setattr__(self, "score", _native_fraction(self.score))
        elif not (
            self.score is None
            or type(self.score) is int
            or (type(self.score) is float and isfinite(self.score))
            or (
                isinstance(self.score, str)
                and re.fullmatch("-?" + _DECIMAL, self.score)
            )
        ):
            raise ValueError("Use a finite number, a rounded decimal string, or None")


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
    display_places: int | None = None

    def __post_init__(self):
        _comparison_name(self.view, self.task, self.scope)
        if type(self.higher_is_better) is not bool:
            raise ValueError("Specify the score direction as True or False")
        if self.display_places is not None and (
            type(self.display_places) is not int or self.display_places < 0
        ):
            raise ValueError("Specify a nonnegative number of decimal places")
        subjects = {"agent" if row.agent else "model" for row in self.results}
        if len(subjects) > 1:
            raise ValueError("Compare models and complete agents separately")
        if self.view != "index" and subjects and self.view not in subjects:
            raise ValueError(f"Expected {self.view} results")


_QWEN_CARD = (
    "https://huggingface.co/Qwen/Qwen3.8-27B/blob/"
    "37561816e66b5b9153b1b64c10968c18c1e6f4a0/README.md"
)

# The four columns in the opening comparison table, in source order.
_LAUNCH = "https://openai.com/index/introducing-gpt-6-3-astra/"
_LAUNCH_DATE = "2026-12-11"


def _launch_results(astra, opus, fable, neon):
    return (
        Result("GPT-6.3 Astra", Fraction(astra)),
        Result("Claude Opus 5.5", Fraction(opus)),
        Result("Claude Fable 5.2", Fraction(fable)),
        Result("Gemini 4 Neon", Fraction(neon)),
    )


_TERMINAL_CREDIT = "An attempt passes when all tests for the terminal task pass."
_PATCH_CREDIT = (
    "Mean patch grade. A failed blocking check or verified solution lookup earns "
    "zero. The remaining rubric awards 70 to 100 percent."
)

# Each agent configuration includes the tool and its reasoning effort.
# Keep the 0–1 values in the dated capture of AA's board until conversion.
_AGENT_SOURCE = (
    "https://github.com/fstandhartinger/model-market-comparison/blob/"
    "aa67710d60b3e5959787368109846f9c2b9f45cb/data/raw/benchmarks/daily-evidence/"
    "2026-12-15T05-18-34-064Z/aa-coding-agents-v2.1.json"
)
_AGENT_DATE = "2026-12-15"
_AGENT_SETTINGS = (
    "AA Coding Agent Index 2.1, three attempts per task with each agent's tools."
)


def _agent_results(*scores):
    codex, claude, antigravity, copilot = (100 * Fraction(s) for s in scores)
    return (
        Result("GPT-6.3 Astra", codex, agent="Codex (Max)"),
        Result(
            "Claude Fable 5.2", claude, agent="Claude Code (Xhigh, Default Fallback)"
        ),
        Result("Gemini 4 Neon", antigravity, agent="Antigravity CLI (Xhigh)"),
        Result("MAI Code 2.1", copilot, agent="GitHub Copilot CLI (Max)"),
    )


PUBLISHED = (
    Evaluation(
        task="terminal",
        benchmark="Terminal-Bench",
        version="2.1",
        credit=_TERMINAL_CREDIT,
        settings="Qwen3.8-27B model card, Terminus harness, Opus 4.6 at Max effort.",
        source_date="2026-11-07",
        source_url=_QWEN_CARD,
        results=(
            Result(
                "Qwen/Qwen3.8-27B",
                Fraction("73.0"),
                base_ids=(("Fireworks", "accounts/fireworks/models/qwen3p8-27b"),),
            ),
            Result(
                "Qwen/Qwen3.6-27B",
                Fraction("63.4"),
                base_ids=(("Fireworks", "accounts/fireworks/models/qwen3p6-27b"),),
            ),
            Result("Qwen3.7-Plus", Fraction("64.0")),
            Result(
                "Muse Glimmer-30B",
                Fraction("51.7"),
                base_ids=(("Fireworks", "accounts/fireworks/models/muse-glimmer-30b"),),
            ),
            Result("Claude Opus 4.6", Fraction("78.2")),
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
        results=_launch_results("67.3", "65.8", "65.8", "61.2"),
    ),
    Evaluation(
        task="patches",
        benchmark="FrontierCode-AA",
        version="2.0",
        credit=_PATCH_CREDIT,
        settings="AA Stirrup, 132 tasks, three attempts each, up to 500 turns per attempt.",
        source_date=_LAUNCH_DATE,
        source_url=_LAUNCH,
        results=_launch_results("48.4", "46.9", "48.8", "44.4"),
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
        results=_launch_results("89.6", "80.5", "85.8", "75.8"),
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
        results=_launch_results("64.0", "59.1", "64.8", "61.5"),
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
        display_places=2,
        results=_agent_results(
            "0.661616161616162",
            "0.641414141414142",
            "0.651515151515151",
            "0.535353535353535",
        ),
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
        display_places=2,
        results=_agent_results(
            "0.445936363636364",
            "0.491775252525253",
            "0.430252272727273",
            "0.392177525252525",
        ),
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
        display_places=2,
        results=_agent_results(
            "0.551075268817204",
            "0.620967741935484",
            "0.67741935483871",
            "0.67741935483871",
        ),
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
        display_places=2,
        results=_agent_results(
            "0.552875931356577",
            "0.584719045291626",
            "0.586395593027045",
            "0.534983471814923",
        ),
    ),
)

# The tables that a maintainer entered the comparisons from. Update
# `confirmed_at` after comparing every entered score with its table again.
ENTERED = (
    {
        "source": "qwen_card",
        "title": "Qwen3.8-27B model card",
        "url": _QWEN_CARD,
        "reason": "The card is cited at one commit, so its scores do not change.",
        "confirmed_at": "2026-12-23",
        "leaves_out": "The card's other benchmarks.",
    },
    {
        "source": "openai_launch",
        "title": "OpenAI's launch table for GPT-6.3 Astra",
        "url": _LAUNCH,
        "reason": "The table is part of a dated announcement.",
        "confirmed_at": "2026-12-23",
        "leaves_out": "The table's five other benchmarks and its costs.",
    },
    {
        "source": "agent_board_capture",
        "title": "Benchmark Heaven's capture of AA's coding agent board",
        "url": _AGENT_SOURCE,
        "reason": "The capture is cited at one commit, so its scores do not change.",
        "confirmed_at": "2026-12-23",
        "leaves_out": "74 of the 78 agent setups in the capture.",
    },
)
