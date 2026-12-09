"""forma core — the brain.

Runs the DESIGN §3 loop: point -> read -> reconcile -> interview -> fill+verify
-> confirm+submit -> learn. Imports no browser and no PDF library; everything
physical happens through a Channel.
"""
from __future__ import annotations

import re

from dataclasses import dataclass, field
from typing import Any, Callable, Iterable

from . import fingerprint as fp
from . import geometry
from . import matcher
from .channels import make_channel, route
from .library import Library, FormMemory
from .model import (
    Decision, FieldKind, FillPlan, FillResult, FormField, FormSpec,
    PlannedField, Question, VerifyReport, boolish, jsonable, truthy,
)


class NeedAnswers(RuntimeError):
    """Raised when a non-interactive run is missing interview answers.

    This is the escalation path made mechanical: rather than guessing, the run
    stops and hands the caller (Hermes, or a human) the exact questions.
    """

    def __init__(self, questions: list[Question], spec: FormSpec):
        self.questions = questions
        self.spec = spec
        keys = ", ".join(q.key for q in questions)
        super().__init__(f"{len(questions)} unanswered field(s): {keys}")


@dataclass
class Policy:
    """DESIGN §7.4, locked: default to escalation.

    Auto-fill requires ALL of: a remembered mapping for this form, a fact that
    exists, that fact confirmed (used at least once), and confidence at or above
    the bar. Everything else escalates to a question.
    """

    min_confidence: float = 0.8
    require_confirmed: bool = True
    require_memory: bool = True
    # An optional field we know nothing about is still *offered* rather than
    # silently dropped: a blank optional field is a real omission on a permit
    # form. Non-interactive callers that don't answer it simply leave it blank,
    # so only REQUIRED gaps ever block a run.
    ask_optional: bool = True
    # A 281-field government form has ~258 optional fields Forma knows nothing
    # about; offering each is technically thorough and practically unusable.
    # But municipal PDFs routinely mark NOTHING required, so this cap must sit
    # above a whole ordinary form (a 35-field street-works permit is a real
    # interview, not bulk data entry) or it silently blanks the lot.
    max_optional_questions: int = 60
    heuristic_suggestion_floor: float = 0.6
    # A document the caller has nominated for any field that asks for an
    # attachment. Forma never goes looking through the filesystem for one -
    # choosing what to send is the person's decision - but once they have
    # named a file, a form that wants it should get it.
    attachment: str | None = None


# A form with more steps than this is a wizard, not a form; stop rather than
# clicking Next forever on a page that keeps re-rendering.
_MAX_STEPS = 12
# The one channel error that means "not yet", rather than "no".
_LATER_STEP = "not visible on the current step"


# ---------------- answer providers ----------------

class AnswerProvider:
    def answer(self, q: Question) -> Any:  # pragma: no cover - interface
        raise NotImplementedError

    def supplied_keys(self) -> set[str] | None:
        """Keys the caller handed over up front, if any.

        Returning None means "I answer by asking a human" - Forma must not
        consult such a provider about fields it decided to skip, or it would
        interrogate someone about 82 blank lines. Returning a set means the
        answers already exist, and an explicitly supplied answer must never be
        dropped by a policy decision.
        """
        return None


@dataclass
class MappingAnswers(AnswerProvider):
    """Answers supplied up front (the Hermes tool path). Missing -> escalate."""

    answers: dict[str, Any] = field(default_factory=dict)
    accept_suggestions: bool = False

    def answer(self, q: Question) -> Any:
        if q.key in self.answers:
            return self.answers[q.key]
        if self.accept_suggestions and q.suggestion not in (None, ""):
            return q.suggestion
        raise KeyError(q.key)

    def supplied_keys(self) -> set[str] | None:
        return set(self.answers)


@dataclass
class InteractiveAnswers(AnswerProvider):
    """One focused question at a time, with a recommended default (DESIGN §3.4)."""

    reader: Callable[[str], str] = input
    writer: Callable[[str], None] = print

    def answer(self, q: Question) -> Any:
        self.writer("")
        self.writer(q.prompt)
        if q.options:
            for i, opt in enumerate(q.options, 1):
                self.writer(f"    {i}. {opt}")
        hint = ""
        if q.suggestion not in (None, ""):
            hint = f" [{q.suggestion}]"
            if q.suggestion_reason:
                self.writer(f"    suggestion: {q.suggestion_reason}")
        if not q.required:
            hint += " (optional - blank to skip)"
        raw = self.reader(f"  > {hint.strip()} ").strip()
        if raw == "" and q.suggestion not in (None, ""):
            return q.suggestion
        if raw == "" and not q.required:
            return None
        if q.options and raw.isdigit() and 1 <= int(raw) <= len(q.options):
            return q.options[int(raw) - 1]
        return raw


# ---------------- results ----------------

@dataclass
class HarvestProposal:
    """One value read off an already-filled form, offered to the library."""

    field_key: str
    label: str
    value: Any
    fact_key: str
    status: str                 # "new" | "same" | "conflict"
    existing_value: Any = None
    accepted: bool | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "field_key": self.field_key, "label": self.label, "value": self.value,
            "fact_key": self.fact_key, "status": self.status,
            "existing_value": self.existing_value, "accepted": self.accepted,
        }


@dataclass
class ResumeReport:
    """Where a form stands when you come back to it."""

    spec: FormSpec
    answered: list[tuple[str, Any]] = field(default_factory=list)
    outstanding: list[str] = field(default_factory=list)
    optional_blank: list[str] = field(default_factory=list)
    recognized: bool = False
    recognition_score: float = 0.0
    filled_before: int = 0
    values_readable: bool = True

    @property
    def caveat(self) -> str:
        """What this report cannot know, said out loud.

        An overlay fill draws answers onto the page; there is no field to
        read a value back out of, and the drawing itself changes where the
        blanks are. Reviewing such a copy therefore lists what the form
        WANTS, not what it already says - and reporting fifty-seven answered
        slots as outstanding, with no warning, is worse than saying nothing.
        """
        if self.values_readable:
            return ""
        return ("this channel cannot read its own answers back: the list "
                "below is what the form wants, not what is still blank")

    def summary(self) -> dict[str, Any]:
        return {
            "form": self.spec.title or self.spec.source,
            "recognized": self.recognized,
            "filled_before": self.filled_before,
            "answered": len(self.answered),
            "outstanding": len(self.outstanding),
            "optional_blank": len(self.optional_blank),
            "outstanding_keys": self.outstanding[:20],
            "values_readable": self.values_readable,
            "caveat": self.caveat,
        }


@dataclass
class HarvestReport:
    spec: FormSpec
    proposals: list[HarvestProposal] = field(default_factory=list)
    empty: list[str] = field(default_factory=list)
    reviewed: bool = False

    @property
    def accepted(self) -> list[HarvestProposal]:
        return [p for p in self.proposals if p.accepted]

    def summary(self) -> dict[str, Any]:
        return {
            "form": {"fingerprint": self.spec.fingerprint, "channel": self.spec.channel,
                     "source": self.spec.source, "title": self.spec.title},
            "reviewed": self.reviewed,
            "learned": [p.to_dict() for p in self.accepted],
            "rejected": [p.to_dict() for p in self.proposals if p.accepted is False],
            "empty_fields": len(self.empty),
            "counts": {
                "new": sum(1 for p in self.accepted if p.status == "new"),
                "same": sum(1 for p in self.accepted if p.status == "same"),
                "conflict": sum(1 for p in self.accepted if p.status == "conflict"),
            },
        }


@dataclass
class RunResult:
    spec: FormSpec
    plan: FillPlan
    report: VerifyReport
    submitted: bool = False
    commit: dict[str, Any] = field(default_factory=dict)
    evidence: dict[str, Any] = field(default_factory=dict)
    recognized: bool = False
    recognition_score: float = 0.0

    def summary(self) -> dict[str, Any]:
        return {
            "form": {
                "fingerprint": self.spec.fingerprint,
                "channel": self.spec.channel,
                "source": self.spec.source,
                "title": self.spec.title,
                "fields": len(self.spec.fields),
            },
            "recognized": self.recognized,
            "recognition_score": round(self.recognition_score, 3),
            "filled": [
                {"key": r.key, "value": r.written, "read_back": r.read_back}
                for r in self.report.results if r.ok
            ],
            "failed": [
                {"key": r.key, "error": r.error} for r in self.report.failures
            ],
            "warnings": [
                {"key": r.key, "warning": r.warning}
                for r in self.report.results if r.warning
            ],
            "skipped": [p.key for p in self.plan.skipped],
            "needs_signature": [
                p.key for p in self.plan.planned
                if p.field.kind is FieldKind.SIGNATURE
                or "signature" in p.reason
            ],
            "sources": {
                p.key: p.source for p in self.plan.planned if p.source
            },
            "submitted": self.submitted,
            "commit": self.commit,
            "render_evidence": self.evidence,
            "ok": self.report.ok,
        }


class Forma:
    def __init__(
        self,
        library: Library | None = None,
        policy: Policy | None = None,
        channel_factory: Callable[..., Any] = make_channel,
    ):
        self.lib = library or Library()
        self.policy = policy or Policy()
        self._channel_factory = channel_factory

    # -------- 2. read --------

    def resolve(self, source: str, on_ready: Callable[[Any], None] | None = None,
                **channel_kwargs) -> tuple[FormSpec, Any]:
        channel = self._channel_factory(source, **channel_kwargs)
        try:
            channel.open(source)
            # The caller's chance to touch the page before the form is READ,
            # not merely before it is written: the corpus uses it to finish a
            # replayed page's initialisation, and a form read too early is a
            # form with fields missing.
            if on_ready is not None:
                on_ready(channel)
            spec = channel.resolve()
            spec.channel = spec.channel or route(source)
            spec.source = spec.source or source
            spec.fingerprint = fp.fingerprint(spec)
        except BaseException:
            # A channel that fails to resolve still owns an open browser. Only
            # run() had a finally: to close it, so a refusal here - a login
            # wall, a page with no form - leaked the Playwright driver, and
            # the NEXT form died with "Sync API inside the asyncio loop".
            # One bad page took the rest of the corpus down with it.
            try:
                channel.close()
            except Exception:
                pass
            raise
        return spec, channel

    # -------- 3. reconcile --------

    def plan(
        self,
        spec: FormSpec,
        *,
        overrides: dict[str, Any] | None = None,
    ) -> tuple[FillPlan, FormMemory | None, float]:
        overrides = {k: v for k, v in (overrides or {}).items()}
        memory, score = fp.match_memory(self.lib, spec)
        # On a scanned form the remembered mappings are keyed by whatever OCR
        # called each blank last time, which is not what it will call them now.
        # Re-attach them by position instead.
        alignment = (geometry.align(spec.fields, memory.mappings)
                     if memory is not None and geometry.has_geometry(spec) else {})
        planned: list[PlannedField] = []
        for f in spec.fields:
            planned.append(self._plan_field(f, memory, overrides, alignment))
        self._respect_field_limits(planned)
        self._cap_optional_questions(planned)
        return FillPlan(spec=spec, planned=planned), memory, score

    @staticmethod
    def _too_long(f: FormField, value: Any) -> bool:
        # Same ordering as _wrong_shape: measure the value the field will
        # actually receive. "2028-06-30" is ten characters, but a year box
        # receives "2028".
        value = _shaped_for(f, value)
        return bool(f.max_length) and len(str(value or "")) > f.max_length

    @staticmethod
    def _wrong_shape(f: FormField, value: Any) -> str:
        # Judge what will actually be WRITTEN, not what was offered: a date
        # part is a number once the field's own format has been applied, and
        # checking before that rejected "2028-06-30" for a year box that was
        # about to receive "2028".
        value = _shaped_for(f, value)
        """Can this field hold a value of this shape at all?

        A number input does not silently accept "412 Victoria Street" - the
        browser refuses it outright. Discovering that at write time means the
        run has already decided the field was handled, and the person is no
        longer in the conversation. Asked instead, the question can say what
        shape the answer has to be.
        """
        text = str(value or "").strip()
        if not text:
            return ""
        mask = str((f.meta or {}).get("mask") or "")
        if mask and not _fits_mask(text, mask):
            # The page advertises the shape it wants and rewrites anything
            # else to fit: a project number written into a "#[#][#]-2025"
            # box came back as "007-2025", verified as a mismatch, and the
            # applicant was no longer in the conversation to be asked.
            return f"this field is masked: the answer has to look like {_mask_example(mask)}"
        if f.kind is FieldKind.CHECKBOX and boolish(value) is None:
            # The channel refuses these, but refusing at write time is late:
            # the run has already decided the field was handled. A label like
            # "Part 1 - No email" matched person.email on keywords alone, and
            # an address went into a tick box on nineteen corpus fields.
            return "this is a tick box: the answer can only be yes or no"
        if f.options and f.kind in (FieldKind.RADIO, FieldKind.SELECT):
            # A choice field can only hold one of its choices. Proposing
            # anything else is a write that cannot land - and on a matrix
            # question it blocked a whole step with "Every row is required".
            if text.lower() not in {str(o).strip().lower() for o in f.options}:
                return f"this field only takes one of {f.options[:4]}"
        if f.kind is not FieldKind.NUMBER:
            return ""
        try:
            float(text.replace(",", "").replace("$", "").strip())
        except ValueError:
            return "this field only takes a number"
        return ""

    def _respect_field_limits(self, planned: list[PlannedField]) -> None:
        """Never propose a value the field cannot hold.

        A PDF text field with /MaxLen stores whatever you give it and prints
        only the first N characters, so refusing at write time is late: the
        run has already decided this field was handled. Ask instead, and say
        how much room there is - "Initials (at most 4 characters)" is a
        question a person can answer.
        """
        for p in planned:
            if p.decision is not Decision.AUTOFILL:
                continue
            shape = self._wrong_shape(p.field, p.value)
            if shape:
                p.decision = Decision.ASK
                p.value = None
                p.confidence = 0.0
                p.reason = f"{shape} - asking for one"
                continue
            if not self._too_long(p.field, p.value):
                continue
            limit = p.field.max_length
            p.decision = Decision.ASK
            p.value = None
            p.confidence = 0.0
            p.reason = (f"this field holds {limit} characters and the value "
                        f"Forma has is longer - asking for one that fits")

    def _cap_optional_questions(self, planned: list[PlannedField]) -> None:
        optional = [p for p in planned
                    if p.decision is Decision.ASK and not p.field.required
                    and not p.source]
        limit = self.policy.max_optional_questions
        if limit is None or len(optional) <= limit:
            return
        # The cap tells questions from boilerplate by the author's REQUIRED
        # flag. Where the author set that flag on nothing, "optional" is not
        # information - it is the absence of it. The flat channel cannot know
        # required-ness at all, and not one of the 70 real PDFs in the corpus
        # sets the flag, so on every large real PDF this dropped EVERY field
        # Forma did not already know: a printed SSHRC grant application came
        # back with 3 of 233 blanks filled, and the corpus as shipped covered
        # 0.327 of its fields while the harness - which lifts the cap - kept
        # reporting 0.987 (DESIGN.md §10.85). Only a form that marks some
        # fields required has told us the rest are optional.
        if not any(p.field.required for p in planned):
            return
        for p in optional:
            p.decision = Decision.SKIP
            p.reason = (f"one of {len(optional)} unknown optional fields - left blank "
                        "(ask for them explicitly if you need them)")

    def _plan_field(
        self, f: FormField, memory: FormMemory | None, overrides: dict[str, Any],
        alignment: dict[str, str] | None = None,
    ) -> PlannedField:
        # A signature is a legal act, not a form field. Forma never signs for
        # the user, so it is not asked and not attempted - it is reported as
        # outstanding work for a human, even when the form marks it required.
        if f.kind is FieldKind.SIGNATURE or matcher.looks_like_signature(f):
            return PlannedField(f, Decision.SKIP, None, "", 0.0,
                                "requires a hand signature - Forma will not sign for you")
        # An attachment is a document someone has to choose. Forma does not
        # go looking through the filesystem for one, and the library holds
        # answers, not files - so unless a path is handed over for this run,
        # this is outstanding work for a human.
        if f.kind is FieldKind.FILE and f.key not in overrides:
            if self.policy.attachment:
                return PlannedField(f, Decision.AUTOFILL, self.policy.attachment,
                                    "attachment", 1.0,
                                    "the document nominated for this run")
            return PlannedField(f, Decision.SKIP, None, "", 0.0,
                                "needs a file to attach - hand Forma a path for "
                                "this field if you want it uploaded")
        # (a) explicit override for this run always wins, and is trusted.
        if f.key in overrides:
            return PlannedField(f, Decision.AUTOFILL, overrides[f.key], "override", 1.0,
                                "value supplied for this run")
        memory_key = (alignment or {}).get(f.key, f.key)
        mapping = memory.mapping_for(memory_key) if memory else None

        # (b) a remembered mapping to a confirmed, confident fact -> auto-fill
        if mapping:
            fact_key = mapping.get("fact_key")
            if fact_key:
                fact = self.lib.get_fact(fact_key)
                if fact is not None:
                    confirmed_ok = fact.confirmed or not self.policy.require_confirmed
                    if confirmed_ok and fact.confidence >= self.policy.min_confidence:
                        return PlannedField(
                            f, Decision.AUTOFILL, fact.value, f"fact:{fact_key}",
                            fact.confidence,
                            f"remembered mapping, fact used {fact.uses}x",
                        )
                    return PlannedField(
                        f, Decision.ASK, None, f"fact:{fact_key}", fact.confidence,
                        "known fact not yet confirmed/confident enough - asking"
                        if not confirmed_ok else "confidence below bar - asking",
                    )
                # mapping points at a fact we no longer hold: never guess.
                return PlannedField(f, Decision.ASK, None, "", 0.0,
                                    f"remembered fact {fact_key!r} is gone - asking")
            if "literal" in mapping:
                return PlannedField(
                    f, Decision.AUTOFILL, mapping["literal"], "memory:literal", 0.85,
                    "literal remembered for this form",
                )

        # (c) heuristic: suggest, never fill (escalation by default)
        fact_key, score = matcher.best_candidate(f)
        if fact_key and score >= self.policy.heuristic_suggestion_floor:
            fact = self.lib.get_fact(fact_key)
            if fact is not None:
                return PlannedField(
                    f, Decision.ASK, None, f"suggest:{fact_key}", score,
                    f"heuristic match to {fact_key} - confirm before filling",
                )

        if not f.required:
            if not self.policy.ask_optional:
                return PlannedField(f, Decision.SKIP, None, "", 0.0,
                                    "optional and unknown - left blank")
            return PlannedField(f, Decision.ASK, None, "", 0.0,
                                "optional and unknown - offered, blank is fine")
        return PlannedField(f, Decision.ASK, None, "", 0.0, "unknown - asking")

    # -------- 4. interview --------

    def questions(self, plan: FillPlan) -> list[Question]:
        out: list[Question] = []
        for p in plan.questions:
            suggestion = None
            reason = ""
            if p.source.startswith(("suggest:", "fact:")):
                fact = self.lib.get_fact(p.source.split(":", 1)[1])
                if fact is not None:
                    suggestion = fact.value
                    reason = (
                        f"library says {fact.key} = {fact.value!r} "
                        f"(confidence {fact.confidence:.2f}, used {fact.uses}x)"
                    )
            f = p.field
            req = " (required)" if f.required else ""
            limit = " (a number)" if f.kind is FieldKind.NUMBER else ""

            if f.max_length:
                limit = f" (at most {f.max_length} characters)"
                if self._too_long(f, suggestion):
                    # Offering a suggestion that would be silently clipped is
                    # worse than offering none.
                    reason = (f"library value {suggestion!r} is too long for this "
                              f"field ({f.max_length} characters)")
                    suggestion = None
            if suggestion is not None and self._wrong_shape(f, suggestion):
                # ...and so is offering one the field cannot hold at all. The
                # matcher reads labels, not kinds: it offered the society's
                # NAME for a tick box labelled "BC Company", the business
                # number for "corporation", an email address for "No email" -
                # fourteen tick boxes across the corpus. Anyone who took the
                # suggestion had their answer refused at write time and the
                # box left unticked.
                reason = (f"library value {suggestion!r} cannot go in this "
                          f"field: {self._wrong_shape(f, suggestion)}")
                suggestion = None
            mask = str((f.meta or {}).get("mask") or "")
            if mask:
                # The page rewrites anything that does not fit, so the shape
                # belongs in the question rather than in the error message
                # afterwards. Said last, so nothing later overwrites it.
                limit = f" (like {_mask_example(mask)})"
            out.append(
                Question(
                    key=f.key,
                    prompt=f"{f.human()}{req}{limit}",
                    kind=f.kind,
                    required=f.required,
                    options=list(f.options),
                    suggestion=suggestion,
                    suggestion_reason=reason,
                    max_length=f.max_length,
                )
            )
        return out

    def interview(self, plan: FillPlan, provider: AnswerProvider) -> FillPlan:
        pending: list[Question] = []
        skipped_unanswered: list[Question] = []
        for q in self.questions(plan):
            try:
                value = provider.answer(q)
            except KeyError:
                if q.required:
                    pending.append(q)      # escalate: a required gap blocks
                else:
                    skipped_unanswered.append(q)
                    target = next(p for p in plan.planned if p.key == q.key)
                    target.decision = Decision.SKIP
                    target.reason = "optional and unanswered - left blank"
                continue
            target = next(p for p in plan.planned if p.key == q.key)
            if value in (None, "") and not q.required:
                target.decision = Decision.SKIP
                target.reason = "left blank in interview"
                continue
            shape = self._wrong_shape(target.field, value)
            if shape:
                target.decision = Decision.SKIP
                target.value = None
                target.reason = f"{shape}, and the answer given is not - left blank"
                continue
            if self._too_long(target.field, value):
                target.decision = Decision.SKIP
                target.value = None
                target.reason = (
                    f"answer is {len(str(value))} characters and this field holds "
                    f"{target.field.max_length} - left blank rather than clipped")
                continue
            target.decision = Decision.AUTOFILL
            target.value = value
            target.confidence = 1.0
            if not target.source.startswith("fact:"):
                target.source = "interview"
            target.reason = "answered in interview"
        self._honour_supplied_skips(plan, provider)
        if pending:
            raise NeedAnswers(pending, plan.spec)
        # A form where every field is optional must not quietly produce an empty
        # fill: if we learned nothing and asked nothing successfully, escalate.
        if skipped_unanswered and not plan.to_fill:
            raise NeedAnswers(skipped_unanswered, plan.spec)
        return plan

    def _honour_supplied_skips(self, plan: FillPlan, provider: AnswerProvider) -> None:
        """A value the caller explicitly supplied outranks any reason Forma had
        for skipping that field."""
        supplied = provider.supplied_keys()
        if not supplied:
            return
        for p in plan.planned:
            if p.decision is not Decision.SKIP or p.key not in supplied:
                continue
            if p.field.kind is FieldKind.SIGNATURE or "signature" in p.reason:
                continue          # the one skip that is never overridable
            try:
                value = provider.answer(Question(key=p.key, prompt=p.field.human(),
                                                 kind=p.field.kind,
                                                 required=p.field.required,
                                                 options=list(p.field.options)))
            except KeyError:
                continue
            if value in (None, ""):
                continue
            shape = self._wrong_shape(p.field, value)
            if shape:
                p.reason = f"{shape}, and the caller's answer is not - left blank"
                continue
            if self._too_long(p.field, value):
                # The one other skip that insisting cannot override: the field
                # would store the value and print a clipped version of it, so
                # honouring the caller here means writing something false.
                p.reason = (
                    f"caller supplied {len(str(value))} characters and this field "
                    f"holds {p.field.max_length} - left blank rather than clipped")
                continue
            p.decision = Decision.AUTOFILL
            p.value = value
            p.confidence = 1.0
            p.source = "interview"
            p.reason = "answer supplied by the caller"

    # -------- 5. fill + verify --------

    def execute(self, channel: Any, plan: FillPlan) -> VerifyReport:
        """Fill and verify, following a multi-step form through its steps.

        A multi-page form keeps its later steps in the DOM but out of reach:
        135 of the 217 fields in the web corpus were behind a Next button, and
        filling only what is on screen measures step one. So the pass repeats:
        write what can be written, ask the channel to advance, and try the
        rest. Advancing is the channel's business - it is the only part that
        knows a Next button from a Submit button - and a channel without an
        `advance` is simply a one-step form.
        """
        results: list[FillResult] = []
        pending = list(plan.to_fill)
        advance = getattr(channel, "advance", None)
        for _ in range(_MAX_STEPS):
            deferred: list[PlannedField] = []
            for p in pending:
                res = self._fill_one(channel, p)
                # A field on a later step is not a failure yet; it is a field
                # we have not reached.
                if not res.ok and advance and _LATER_STEP in (res.error or ""):
                    deferred.append(p)
                else:
                    results.append(res)
            if not deferred or advance is None:
                pending = deferred
                break
            try:
                moved = bool(advance())
            except Exception:
                moved = False
            if not moved:
                pending = deferred
                break
            pending = deferred
        # whatever is still out of reach is reported, not silently dropped -
        # with the page's own reason for refusing to move, which is usually a
        # required field it will not let us past.
        blocked = ""
        refusal = getattr(channel, "advance_refusal", None)
        if pending and refusal:
            try:
                said = refusal()
            except Exception:
                said = ""
            if said:
                blocked = f" - {said}"
        thrown = getattr(channel, "page_errors", None)
        if pending and thrown and not blocked:
            try:
                oops = [e for e in (thrown() or []) if e]
            except Exception:
                oops = []
            if oops:
                # The page's own script fell over. That is a different
                # failure from a form that refuses an answer, and it is the
                # only one that explains a Next button which neither moves
                # nor complains.
                blocked = f" - the page's own script threw: {oops[0]}"
        reader = getattr(channel, "validation_errors", None)
        if pending and reader and not blocked:
            try:
                seen = reader() or []
            except Exception:
                seen = []
            # Prefer the message pinned to a field over the page-level
            # banner: "q153_typeA: This field is required" is actionable,
            # "There is 1 error on this page" is not.
            seen.sort(key=lambda e: (e.get("field") is None,
                                     "error" in str(e.get("message", "")).lower()))
            named = "; ".join(
                f"{e.get('field') or 'a field'}: {e.get('message')}"
                + (f" (answered by a widget: {e['widget']})" if e.get("widget") else "")
                for e in seen[:3] if e.get("message"))
            if named:
                blocked = f" - the form says: {named}"
        paginated = True
        asks = getattr(channel, "has_next_control", None)
        if asks:
            try:
                paginated = bool(asks())
            except Exception:
                paginated = True
        # A form where NOTHING is visible has not rendered at all - which is a
        # different thing from a form whose conditions hide these fields, and
        # saying so is the difference between "this does not apply to you" and
        # "the page never came up".
        blank = False
        eyes = getattr(channel, "visible_keys", None)
        if pending and eyes:
            try:
                blank = not eyes()
            except Exception:
                blank = False
        for p in pending:
            if blocked and ("submit-typed" in blocked or "driven by its server" in blocked):
                # the form HAS a way forward; Forma is declining to press it
                reason = (f"could not reach this field: it is on a later step"
                          f"{blocked}")
            elif blank:
                reason = ("the page never rendered this form: not one of its "
                          "fields is visible, so there was nothing to fill")
            elif paginated:
                reason = (
                    f"could not reach this field: it is on a later step and the "
                    f"form would not advance{blocked}")
            else:
                reason = ("this field is hidden by the form's own conditions - "
                          "it appears only for an applicant those conditions "
                          "apply to, so there is nothing here to fill")
            results.append(FillResult(p.key, False, p.value, None, reason))
        return VerifyReport(results)

    def _fill_one(self, channel: Any, p: PlannedField) -> FillResult:
        # The form usually says what shape it wants - "MM-DD-YYYY",
        # "(000) 000-0000" - in the placeholder. Ignoring that is how a
        # multi-step form refuses to advance: the value is right, the
        # punctuation is not, and the page will not let you past its own
        # validator.
        shaped = _shaped_for(p.field, p.value)
        if shaped != p.value:
            p.value = shaped
        try:
            res = channel.set_field(p.key, p.value)
        except Exception as exc:  # a channel blow-up is a field failure, not a crash
            return FillResult(p.key, False, p.value, None, f"{type(exc).__name__}: {exc}")
        if res.ok:
            # verify by reading the value back out of the live form
            try:
                res.read_back = channel.read_field(p.key)
            except Exception as exc:
                res.ok = False
                res.error = f"verify failed: {exc}"
            else:
                if not _values_agree(p.field, p.value, res.read_back):
                    res.ok = False
                    res.error = (
                        f"verify mismatch: wrote {p.value!r}, form reads {res.read_back!r}"
                    )
        return res

    # -------- 7. learn --------

    def learn(
        self,
        spec: FormSpec,
        plan: FillPlan,
        report: VerifyReport,
        *,
        name: str = "",
        corrections: dict[str, Any] | None = None,
    ) -> FormMemory:
        corrections = corrections or {}
        mem = self.lib.get_memory(spec.fingerprint) or FormMemory(fingerprint=spec.fingerprint)
        mem.channel = spec.channel
        mem.name = name or mem.name or spec.title or spec.fingerprint
        if spec.source and spec.source not in mem.sources:
            mem.sources.append(spec.source)
            del mem.sources[:-5]
        mem.field_keys = [f.key for f in spec.fields]
        if geometry.has_geometry(spec):
            mem.geometry = geometry.signature(spec)
        mem.fills += 1
        ok_keys = {r.key for r in report.results if r.ok}
        self.lib.save_memory(mem)
        alignment = (geometry.align(spec.fields, mem.mappings)
                     if geometry.has_geometry(spec) else {})

        def remember(p, fact_key, corrected=False):
            g = geometry.of_field(p.field)
            self.lib.remember_mapping(
                spec.fingerprint, alignment.get(p.key, p.key), fact_key=fact_key,
                label=p.field.human(), corrected=corrected,
                geo=g.as_list() if g else None)

        for p in plan.planned:
            if p.key in corrections:
                # a correction supersedes: fact updated, mapping re-pointed
                fact_key = _fact_key_for(p)
                self.lib.put_fact(fact_key, corrections[p.key], label=p.field.human(),
                                  confidence=1.0, source="correction")
                remember(p, fact_key, corrected=True)
                continue
            if p.decision is not Decision.AUTOFILL or p.key not in ok_keys:
                continue
            if p.source.startswith("fact:"):
                fact_key = p.source.split(":", 1)[1]
                self.lib.put_fact(fact_key, p.value, label=p.field.human(),
                                  confidence=max(0.9, p.confidence))
                self.lib.touch_fact(fact_key)
                remember(p, fact_key)
            elif p.source in ("interview", "override"):
                fact_key = _fact_key_for(p)
                self.lib.put_fact(fact_key, p.value, label=p.field.human(), confidence=0.9,
                                  source=p.source)
                self.lib.touch_fact(fact_key)
                remember(p, fact_key)
        return self.lib.get_memory(spec.fingerprint) or mem

    # -------- harvest: the loop run backwards --------

    def review(self, source: str, **channel_kwargs) -> "ResumeReport":
        """Come back to a form and say where it stands.

        A grant application is not filled in one sitting. Somebody starts it,
        leaves it, and comes back - possibly to a copy a colleague touched,
        possibly a week later. What they need first is not more filling: it
        is an honest account of what the form already says and what it still
        wants.

        This reads the form as it is now, not as Forma remembers it. Whatever
        put a value there - Forma last week, the applicant by hand, the
        builder's own save-and-resume - an answered field is answered.
        """
        spec, channel = self.resolve(source, **channel_kwargs)
        try:
            memory, score = fp.match_memory(self.lib, spec)
            # What is still WORTH doing, not merely what the form marks
            # required: most government PDFs mark nothing required at all,
            # and "0 outstanding" on a half-empty form is a useless answer.
            plan, _, _ = self.plan(spec)
            actionable = {p.key for p in plan.to_fill} | {
                q.key for q in self.questions(plan)}
            answered: list[tuple[str, Any]] = []
            outstanding: list[str] = []
            optional_blank: list[str] = []
            for f in spec.fields:
                value = f.current_value
                filled = (truthy(value) if f.kind is FieldKind.CHECKBOX
                          else bool(str(value or "").strip()))
                if filled:
                    answered.append((f.key, value))
                elif (f.kind is FieldKind.SIGNATURE
                        or matcher.looks_like_signature(f)):
                    outstanding.append(f.key)      # always a human's to do
                elif f.required or f.key in actionable:
                    outstanding.append(f.key)
                else:
                    optional_blank.append(f.key)
            return ResumeReport(
                spec=spec, answered=answered, outstanding=outstanding,
                optional_blank=optional_blank,
                recognized=memory is not None, recognition_score=score,
                filled_before=memory.fills if memory else 0,
                values_readable=getattr(channel, "reads_back_values", True))
        finally:
            channel.close()

    def propose(self, spec: FormSpec) -> HarvestReport:
        """Read the values already sitting in a completed form.

        Cold start is the real tax on this system: the BC well form has 281
        fields, and every new form begins from near-zero. A form the user filled in
        by hand last year is the cheapest library seed available - it is a set
        of answers she has already vouched for by submitting them.
        """
        report = HarvestReport(spec=spec)
        for f in spec.fields:
            value = f.current_value
            if f.kind is FieldKind.SIGNATURE or matcher.looks_like_signature(f):
                continue
            if f.kind is FieldKind.CHECKBOX:
                # an unchecked box is an absence of evidence, not a fact
                if not truthy(value):
                    report.empty.append(f.key)
                    continue
                value = True
            elif value in (None, "", "Off"):
                report.empty.append(f.key)
                continue
            elif _is_noise(f, value):
                # Not everything on a filled form is a fact. A single
                # character, or a radio's internal state token ("0", "2"),
                # is an artefact of how the form is built, not something
                # anyone would type again - and 725 of them on the real
                # corpus is a review queue nobody will read.
                report.empty.append(f.key)
                continue
            fact_key = matcher.exact_alias(f) or f"form.{_normalize(f.human() or f.key)}"
            existing = self.lib.get_fact(fact_key)
            if existing is None:
                status, prior = "new", None
            elif existing.value == value:
                status, prior = "same", existing.value
            else:
                status, prior = "conflict", existing.value
            report.proposals.append(
                HarvestProposal(field_key=f.key, label=f.human(), value=value,
                                fact_key=fact_key, status=status, existing_value=prior)
            )
        return report

    def commit_harvest(
        self,
        report: HarvestReport,
        *,
        name: str = "",
        remember_form: bool = True,
    ) -> HarvestReport:
        """Write accepted proposals into the library.

        A harvested fact is born *confirmed* only when a human reviewed it.
        Provenance alone is not vouching: escalation-by-default means an
        unreviewed bulk import must still be confirmed at first use.
        """
        spec = report.spec
        for p in report.accepted:
            self.lib.put_fact(
                p.fact_key, p.value, label=p.label,
                confidence=0.9 if report.reviewed else 0.6,
                source="harvest" if p.status != "conflict" else "correction",
            )
            if report.reviewed:
                self.lib.touch_fact(p.fact_key)
            if remember_form:
                fld = spec.by_key(p.field_key)
                g = geometry.of_field(fld) if fld else None
                self.lib.remember_mapping(spec.fingerprint, p.field_key,
                                          fact_key=p.fact_key, label=p.label,
                                          geo=g.as_list() if g else None)
        if remember_form and report.accepted:
            mem = self.lib.get_memory(spec.fingerprint) or FormMemory(fingerprint=spec.fingerprint)
            mem.channel = spec.channel
            mem.name = name or mem.name or spec.title or spec.fingerprint
            mem.field_keys = [f.key for f in spec.fields]
            if geometry.has_geometry(spec):
                mem.geometry = geometry.signature(spec)
            if spec.source and spec.source not in mem.sources:
                mem.sources.append(spec.source)
                del mem.sources[:-5]
            self.lib.save_memory(mem)
        self.lib.log_run({"fingerprint": spec.fingerprint, "source": spec.source,
                          "channel": spec.channel, "harvest": jsonable(report.summary())})
        return report

    def harvest(
        self,
        source: str,
        *,
        review: Callable[[HarvestProposal], bool] | None = None,
        name: str = "",
        channel_kwargs: dict[str, Any] | None = None,
    ) -> HarvestReport:
        spec, channel = self.resolve(source, **(channel_kwargs or {}))
        try:
            report = self.propose(spec)
        finally:
            channel.close()
        for p in report.proposals:
            p.accepted = True if review is None else bool(review(p))
        report.reviewed = review is not None
        return self.commit_harvest(report, name=name)

    # -------- the whole loop --------

    def run(
        self,
        source: str,
        provider: AnswerProvider | None = None,
        *,
        overrides: dict[str, Any] | None = None,
        submit: bool = False,
        learn: bool = True,
        name: str = "",
        channel_kwargs: dict[str, Any] | None = None,
        on_confirm: Callable[[RunResult], bool] | None = None,
        on_ready: Callable[[Any], None] | None = None,
    ) -> RunResult:
        spec, channel = self.resolve(source, on_ready=on_ready,
                                     **(channel_kwargs or {}))
        try:
            plan, memory, score = self.plan(spec, overrides=overrides)
            if provider is not None:
                self.interview(plan, provider)
            elif plan.questions:
                raise NeedAnswers(self.questions(plan), spec)
            report = self.execute(channel, plan)
            # On the weaker rungs the only proof a value landed is what the page
            # looks like afterwards; carry that evidence out to the caller.
            evidence = dict(getattr(channel, "render_reports", {}) or {})
            result = RunResult(spec, plan, report, False, {}, evidence=evidence,
                               recognized=memory is not None, recognition_score=score)
            # DESIGN §3.6: nothing goes out without explicit approval.
            approved = submit
            if submit and on_confirm is not None:
                approved = bool(on_confirm(result))
            if approved:
                result.commit = channel.commit(submit=True)
                result.submitted = True
            else:
                result.commit = channel.commit(submit=False)
            if learn:
                self.learn(spec, plan, report, name=name)
            self.lib.log_run({
                "fingerprint": spec.fingerprint,
                "source": spec.source,
                "channel": spec.channel,
                "summary": jsonable(result.summary()),
            })
            return result
        finally:
            channel.close()


def _is_noise(f: FormField, value: Any) -> bool:
    """Is this value an artefact of the form rather than an answer?"""
    text = str(value).strip()
    if len(text) < 2:
        return True
    if f.kind in (FieldKind.RADIO, FieldKind.SELECT) and text.isdigit():
        # "0", "12": the state a radio stores, not the choice a person made
        return True
    return False


def _normalize(text: str) -> str:
    from .library import normalize_key
    return normalize_key(text)


def _fact_key_for(p: PlannedField) -> str:
    if p.source.startswith(("fact:", "suggest:")):
        return p.source.split(":", 1)[1]
    exact = matcher.exact_alias(p.field)
    if exact and _plausible_global(p.field, p.value):
        return exact
    # No confident global home for this answer: keep it in the form-scoped
    # namespace rather than polluting the shared facts.
    from .library import normalize_key
    return f"form.{normalize_key(p.field.human() or p.key)}"


def _plausible_global(f: FormField, value: Any) -> bool:
    """Is this answer worth remembering as a FACT about the user, not just about
    this form?

    A global key is shared by every form that ever matches it, so one junk
    answer poisons all of them. The corpus watched `person.phone` become "2" -
    a single character picked up from a matrix cell - and every later form
    that wanted a phone number then wrote "2" into it and was rejected by the
    page's own mask. Two cheap guards: a global answer has to be long enough
    to be an answer, and if the field advertises a shape it has to fit it.
    """
    text = str(value or "").strip()
    if len(text) < 3:
        return False
    hint = _format_hint(f)
    if hint:
        wanted = sum(1 for c in hint if c in _MASK_CHARS)
        if wanted and sum(1 for c in text if c.isdigit()) != wanted:
            return False
    return True


_MASK_CHARS = set("0#X9_")
_HINT_RE = re.compile(r"(?:format|pattern)\s*[:\-]?\s*([()#0-9XxYyMmDd\-/. ]{6,24})", re.I)


def _format_hint(f: FormField) -> str:
    """The shape this field says it wants.

    Usually the placeholder. But a form is just as likely to print it in the
    label - "Organization Phone Format: (000) 000-0000" - and a validator that
    wants the punctuation does not care where it told you. Missing that costs
    a whole multi-step form: the phone is rejected, Next refuses, and every
    field on every later step is out of reach.
    """
    place = (f.placeholder or "").strip()
    if place:
        return place
    found = _HINT_RE.search(f.label or "")
    if found:
        return found.group(1).strip()
    # Or in an attribute, where only the page can see it: JotForm writes
    # maskvalue="(###) ###-####". Shaped through it, a phone number lands
    # punctuated the way the validator wants instead of being rewritten.
    mask = str((f.meta or {}).get("mask") or "").strip()
    return _mask_example(mask) if mask else ""


_ISO_DATE = re.compile(r"^(\d{4})-(\d{2})-(\d{2})$")

# "Year 4 digits. Month 2 digits. Day 2 digits." - how the CRA's tooltips
# describe a date comb. Explicit pairs only: "Enter the fiscal year-end ...
# Month 2 digits. Day 2 digits" mentions a year first and wants four
# characters of month and day, so a bare mention of a part means nothing.
_DIGIT_PART = re.compile(r"\b(year|month|day)s?\W{0,3}(\d)\s*digits?\b", re.I)
_KEY_ORDER = re.compile(r"(YYYYMMDD|DDMMYYYY|MMDDYYYY|YYYYMM|MMYYYY|MMDD|DDMM)")


def _comb_date_order(f: FormField) -> list[tuple[str, int]]:
    """The parts and widths a separator-less date box asks for, if it SAYS.

    Found by accounting for every field the corpus found and did not write:
    thirty-two CRA date combs were left blank, each holding 8 (or 4)
    characters, each told "2026-09-26", and each stating its own format in
    its name (DateYYYYMMDD_Comb) or its tooltip. A person writes 20260926.
    Nothing is guessed: the stated widths must add up to the box's width.
    """
    width = f.max_length or 0
    if not width:
        return []
    parts: list[tuple[str, int]] = []
    tok = _KEY_ORDER.search(f.key or "")
    if tok:
        for run in re.findall(r"Y+|M+|D+", tok.group(1)):
            parts.append((run[0], len(run)))
    else:
        text = str((f.meta or {}).get("tooltip") or f.label or "")
        for name, n in _DIGIT_PART.findall(text):
            parts.append((name[0].upper(), int(n)))
    if not parts or len({p for p, _ in parts}) != len(parts):
        return []
    if sum(w for _, w in parts) != width:
        return []
    if any((p == "Y" and w not in (2, 4)) or (p != "Y" and w != 2)
           for p, w in parts):
        return []
    return parts


def _shaped_for(f: FormField, value: Any) -> Any:
    """Re-punctuate a value into the format the field advertises.

    Only punctuation moves. The digits, and the order of the digits, are the
    caller's answer and are never invented or dropped: if they do not fit the
    mask the value is left exactly as it was, and the form can say so.
    """
    if not isinstance(value, str) or not value.strip():
        return value
    text = value.strip()
    part = (f.meta or {}).get("datepart")
    if not part:
        # the channel may not have labelled it; the name says it plainly
        tail = re.search(r"\[(month|day|year)\]$", f.key or "", re.I)
        part = tail.group(1).lower() if tail else None
    if not part:
        # Formstack names the boxes outright - "Month", "Day", "Year",
        # "Hours", "Minutes" - and a form that splits a date three ways is
        # asking for three numbers however it spells them.
        word = (f.label or f.key or "").strip().lower()
        if word in ("month", "day", "year", "hours", "hour", "minutes",
                    "minute", "meridiem"):
            part = {"hour": "hours", "minute": "minutes"}.get(word, word)
    if part:
        # One box of a three-box date. Sending the whole date - or worse, the
        # phone number these boxes are typed as - is how a form comes back
        # with "Enter a valid date" and refuses to advance.
        iso = _ISO_DATE.match(text.split()[0] if text.split() else text)
        if iso and part in ("year", "month", "day"):
            return {"year": iso.group(1), "month": iso.group(2),
                    "day": iso.group(3)}[part]
        if part == "meridiem":
            return "AM" if text.strip().upper() not in ("AM", "PM") else text.strip().upper()
        if part in ("hours", "minutes"):
            clock = re.search(r"(\d{1,2}):(\d{2})", text)
            if clock:
                return clock.group(1) if part == "hours" else clock.group(2)
            return "09" if part == "hours" else "00"
        return text
    order = _comb_date_order(f)
    if order:
        # A date written into a comb of boxes with no separators, in the
        # order the field itself states. Only the punctuation goes: the
        # digits are the caller's, and a value that is not a whole ISO date
        # is left exactly as it was.
        iso = _ISO_DATE.match(text)
        if iso:
            got = {"Y": iso.group(1), "M": iso.group(2), "D": iso.group(3)}
            return "".join(got[part][-width:] for part, width in order)
    hint = _format_hint(f)
    if not hint:
        return value
    upper = hint.upper()
    # a date pattern: MM-DD-YYYY, YYYY/MM/DD, DD.MM.YYYY
    if {"Y", "M", "D"} <= set(upper) and any(c in upper for c in "-/."):
        iso = re.match(r"^(\d{4})-(\d{2})-(\d{2})$", text)
        if iso:
            y, m, d = iso.groups()
            out = upper.replace("YYYY", y).replace("MM", m).replace("DD", d)
            if not any(c.isalpha() for c in out):
                return out
        return value
    # a digit mask: (000) 000-0000, ###-###
    body = {c for c in hint if c.isalnum()}
    # "#" is not alnum, so a mask written as (###) ###-#### left `body` empty
    # and fell straight through unshaped - and was then judged against itself
    # and refused. An all-symbol mask is still a digit mask.
    if (body <= _MASK_CHARS) and any(c in _MASK_CHARS for c in hint):
        digits = [c for c in text if c.isdigit()]
        if len(digits) == sum(1 for c in hint if c in _MASK_CHARS):
            out, it = [], iter(digits)
            for c in hint:
                out.append(next(it) if c in _MASK_CHARS else c)
            return "".join(out)
    return value


def _mask_parts(mask: str) -> list[tuple[str, bool]]:
    """(token, optional) for each position of a builder's input mask.

    `#` is a required digit and `[#]` an optional one; anything else is a
    literal the page will insert itself.
    """
    parts: list[tuple[str, bool]] = []
    i = 0
    while i < len(mask):
        if mask[i] == "[" and i + 2 < len(mask) and mask[i + 2] == "]":
            parts.append((mask[i + 1], True))
            i += 3
        else:
            parts.append((mask[i], False))
            i += 1
    return parts


def _fits_mask(text: str, mask: str) -> bool:
    """Would the page keep this value as typed, or rewrite it?"""
    chars = list(text)
    for token, optional in _mask_parts(mask):
        want_digit = token in ("#", "9")
        if not chars:
            return optional or not want_digit if optional else False
        c = chars[0]
        if want_digit:
            if c.isdigit():
                chars.pop(0)
            elif not optional:
                return False
        elif token in ("*", "A", "a"):
            chars.pop(0)
        else:                              # a literal the mask supplies
            if c == token:
                chars.pop(0)
            elif not optional:
                return False
    return not chars


def _mask_example(mask: str) -> str:
    """The mask as something a person can read: "###-2025"."""
    out = []
    for token, optional in _mask_parts(mask):
        out.append(token if not optional else token)
    return "".join(out)


def _values_agree(f: FormField, wrote: Any, read: Any) -> bool:
    """Verification is per-kind: a checkbox reads back a bool, a number may
    round-trip as a string, and a <select> may normalise whitespace."""
    if f.kind is FieldKind.CHECKBOX:
        return bool(read) == truthy(wrote)
    if f.kind is FieldKind.FILE:
        return bool(read)
    if wrote is None:
        return read in (None, "")
    if f.kind is FieldKind.NUMBER:
        try:
            return float(str(read).strip()) == float(str(wrote).strip())
        except (TypeError, ValueError):
            pass
    if f.kind in (FieldKind.RADIO, FieldKind.SELECT):
        # The page's own casing is not a failed write: a styled radio whose
        # label is an empty box reads back as its value ("yes") while the
        # option a person sees says "Yes".
        if str(read).strip().lower() == str(wrote).strip().lower():
            return True
    if f.kind is FieldKind.TEL:
        # An input mask is not a failed write. A phone field that accepts
        # "250-352-4417" and shows "(250) 352-4417" has stored exactly what it
        # was given; comparing the punctuation reports every masked field on
        # the page as broken.
        digits = lambda v: "".join(c for c in str(v) if c.isdigit())  # noqa: E731
        if digits(read) and digits(read) == digits(wrote):
            return True
    return str(read).strip() == str(wrote).strip()
