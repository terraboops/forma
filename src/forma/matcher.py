"""Label -> fact heuristics.

This module deliberately only *suggests*. DESIGN §7.4 locks escalation-by-
default, so a heuristic hit is never sufficient to auto-fill; it becomes the
recommended default attached to an interview question. Only form-memory (a
mapping the user has already confirmed by using it) can promote a field to
auto-fill.
"""
from __future__ import annotations

import re

from .model import FormField, FieldKind

# canonical fact key -> phrases that commonly label it
ALIASES: dict[str, list[str]] = {
    "person.full_name": ["full name", "your name", "name of applicant", "applicant name", "contact name"],
    "person.first_name": ["first name", "given name", "forename"],
    "person.last_name": ["last name", "surname", "family name"],
    "person.email": ["email", "e-mail", "email address", "contact email"],
    # "Telephone number" is the single commonest way a government form asks
    # for a phone, and it was not here: 27 real corpus values sat in
    # form-scope for want of the word "number" after "telephone".
    "person.phone": ["phone", "telephone", "phone number", "telephone number",
                     "telephone no", "phone no", "mobile", "cell"],
    "person.pronouns": ["pronouns"],
    "org.legal_name": ["organization", "organisation", "org name", "organizer", "organiser",
                       "company", "legal name", "business name", "society name",
                       "presenting organization", "applicant organization"],
    "org.website": ["website", "web site", "url", "homepage"],
    # NOT "registration number": on the BC well form that is the driller's
    # licence number, and the generic phrase appears on half of all forms.
    "org.charity_number": ["charity number", "charity registration number", "cra bn",
                           "cra business number", "business number",
                           "incorporation number", "society registration number"],
    "address.street": ["address", "street address", "mailing address", "address line 1"],
    "address.city": ["city", "town", "municipality"],
    "address.province": ["province", "state", "region"],
    "address.postal_code": ["postal code", "post code", "zip", "zip code"],
    "address.country": ["country"],
    "event.name": ["event name", "name of event", "title of event"],
    "event.date": ["event date", "date of event", "start date"],
    "event.description": ["description", "event description", "describe your event", "details"],
    "event.attendance": ["expected attendance", "number of attendees", "estimated attendance"],
}

_NON = re.compile(r"[^a-z0-9]+")


def _norm(text: str) -> str:
    return _NON.sub(" ", str(text or "").lower()).strip()


_ASKS_FOR_PROSE = re.compile(
    r"^(how|why|what|when|where|who|which|describe|explain|list|provide|"
    r"outline|tell|summar)", re.I)


def _wants_prose(field: FormField) -> bool:
    """Is this label a question rather than the name of a thing?

    "How long has the organization operated in the community" contains the
    word "organization", and containment alone was enough to offer the org's
    legal name as the answer. A suggestion is not a fill, but a wrong default
    is still a wrong answer somebody may accept.
    """
    label = str(field.label or "").strip()
    if not label:
        return False
    return bool("?" in label or _ASKS_FOR_PROSE.match(label)
                or len(label.split()) > 8)


def candidates(field: FormField) -> list[tuple[str, float]]:
    """Return [(fact_key, score)] best-first. Score in 0..1, never 1.0 for a
    pure heuristic — that headroom is what keeps heuristics below the
    auto-fill bar."""
    haystacks = [_norm(field.label), _norm(field.key), _norm(field.placeholder)]
    prose = _wants_prose(field)
    scored: dict[str, float] = {}
    for fact_key, phrases in ALIASES.items():
        best = 0.0
        for phrase in phrases:
            p = _norm(phrase)
            for weight, hay in zip((1.0, 0.85, 0.7), haystacks):
                if not hay:
                    continue
                if hay == p:
                    best = max(best, 0.9 * weight)
                elif prose:
                    # a question takes an answer, not a stored fact - unless
                    # the whole label IS the name of one, handled above
                    continue
                elif p in hay or (hay in p and len(hay) >= 0.5 * len(p)):
                    # longer overlap on a shorter haystack is a better signal.
                    # The length floor is the other direction: "Pres" sits
                    # inside "presenting organization", and a four-letter
                    # label was being offered the organisation's legal name
                    # as the president's name.
                    ratio = len(p) / max(len(hay), len(p))
                    best = max(best, (0.55 + 0.3 * ratio) * weight)
        if best > 0:
            scored[fact_key] = best
    # kind agreement nudges: an <input type=email> labelled "contact" is email
    kind_hint = {
        FieldKind.EMAIL: "person.email",
        FieldKind.TEL: "person.phone",
        FieldKind.URL: "org.website",
    }.get(field.kind)
    if kind_hint:
        scored[kind_hint] = max(scored.get(kind_hint, 0.0), 0.75)
    return sorted(scored.items(), key=lambda kv: -kv[1])


def best_candidate(field: FormField) -> tuple[str | None, float]:
    c = candidates(field)
    return (c[0][0], c[0][1]) if c else (None, 0.0)


# A real signature widget is one thing; far more common on municipal forms is a
# plain TEXT field sitting on the signature line - Adobe Sign's
# "Signature5_es_:signer:signature", or simply a box labelled "Signature of the
# Applicant". Typing a name into one of those is forging a signature, so they
# are detected by name and treated exactly like a signature widget.
_SIGNATURE_RE = re.compile(
    r"(_es_:signer:signature|\bsignature\b|\bsigned by\b|\bsign here\b)", re.I)
_NOT_SIGNATURE_RE = re.compile(
    r"(signature\s*date|date\s*of\s*signature|printed\s*name)", re.I)


def looks_like_signature(field: FormField) -> bool:
    # A tick box cannot be signed. BC's employment-standards variance form
    # has a checklist item "Written signature, personal phone number and
    # email, for employees in support of the variance" - a box you tick to
    # say you ATTACHED them - and the word alone sent it to "Forma will not
    # sign for you", so it was never ticked.
    if field.kind is FieldKind.CHECKBOX:
        return False
    for text in (field.key, field.label, field.placeholder):
        t = str(text or "")
        if not t:
            continue
        if _NOT_SIGNATURE_RE.search(t):
            continue
        if _SIGNATURE_RE.search(t):
            return True
    return False


_EXACT: dict[str, str] = {
    _norm(phrase): fact_key
    for fact_key, phrases in ALIASES.items()
    for phrase in phrases
}


def exact_alias(field: FormField) -> str | None:
    """A *conservative* match, used when minting a NEW global fact key.

    Fuzzy scoring is fine for suggesting ("this looks like your email"), but it
    is the wrong bar for deciding that an answer belongs in the shared
    namespace: a fuzzy hit filed "Emergency contact name" under
    `person.full_name`, which would then leak into every other form's "Your
    name". So a new global key requires an exact alias hit on the whole label
    (or on one slash-separated part of it, since real labels read
    "Organizer / Society name"), or an unambiguous input-type hint.
    """
    parts: list[str] = []
    for text in (field.label, field.key, field.placeholder):
        n = _norm(text)
        if not n:
            continue
        parts.append(n)
        parts.extend(_norm(seg) for seg in re.split(r"[/|,]", str(text)) if _norm(seg))
    for part in parts:
        if part in _EXACT:
            return _EXACT[part]
    return {
        FieldKind.EMAIL: "person.email",
        FieldKind.TEL: "person.phone",
        FieldKind.URL: "org.website",
    }.get(field.kind)
