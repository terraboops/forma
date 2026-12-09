"""Forma - a personal form-filling agent core.

Layering (DESIGN §1): this package is the standalone core. It knows nothing
about Hermes. Drivers (the CLI, `forma.tool`, or a human) sit above it.
"""
from .core import (
    Forma, Policy, NeedAnswers, RunResult, HarvestProposal, HarvestReport,
    AnswerProvider, MappingAnswers, InteractiveAnswers,
)
from .library import Library, Fact, FormMemory
from .model import (
    Decision, FieldKind, FillPlan, FormField, FormSpec, Question, jsonable,
)
from .channels import route, make_channel, ChannelError, NotFillable

__version__ = "0.1.0"
__all__ = [
    "Forma", "Policy", "NeedAnswers", "RunResult", "HarvestProposal",
    "HarvestReport", "AnswerProvider",
    "MappingAnswers", "InteractiveAnswers", "Library", "Fact", "FormMemory",
    "Decision", "FieldKind", "FillPlan", "FormField", "FormSpec", "Question",
    "jsonable", "route", "make_channel", "ChannelError", "NotFillable",
    "__version__",
]
