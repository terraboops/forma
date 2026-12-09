"""forma-lib — the persistent answer library.

LOCKED DECISION (DESIGN §7.2): plain files, no SQLite. That means we hand-roll
the three things a DB would have given us for free:

  * atomicity   -> write to a temp file in the same dir, then os.replace()
  * an index    -> index.json, a *pointer* file, never the source of truth
  * dedup/prune -> explicit, bounded history + prune()

Two stores, exactly as the design specifies:
  facts        - stable things about the user/org/people/places
  form-memory  - per-form field->source mappings, keyed by FINGERPRINT not URL
                 (Risk #3: government URLs churn)
"""
from __future__ import annotations

import json
import os
import re
import tempfile
import time
from dataclasses import dataclass, field, asdict
from pathlib import Path
from typing import Any

SCHEMA_VERSION = 1
MAX_HISTORY = 5


def default_home() -> Path:
    return Path(os.environ.get("FORMA_HOME", Path.home() / ".forma"))


def _atomic_write_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=str(path.parent), prefix=".tmp-", suffix=".json")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(data, fh, indent=2, sort_keys=True, ensure_ascii=False)
            fh.write("\n")
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, path)
        os.chmod(path, 0o600)          # DESIGN §5: permission-gated, local only
    except BaseException:
        if os.path.exists(tmp):
            os.unlink(tmp)
        raise


def _read_json(path: Path, default: Any) -> Any:
    if not path.exists():
        return default
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise LibraryCorrupt(f"{path} is not valid JSON: {exc}") from exc


class LibraryCorrupt(RuntimeError):
    pass


@dataclass
class Fact:
    key: str
    value: Any
    label: str = ""
    confidence: float = 0.5
    uses: int = 0
    version: int = 1
    source: str = "interview"
    created: float = field(default_factory=time.time)
    updated: float = field(default_factory=time.time)
    history: list[dict[str, Any]] = field(default_factory=list)
    tags: list[str] = field(default_factory=list)

    @property
    def confirmed(self) -> bool:
        """DESIGN §7.4: auto-fill only from a fact confirmed (>=1 use)."""
        return self.uses >= 1


@dataclass
class FormMemory:
    """What we learned about one recognized form."""

    fingerprint: str
    name: str = ""
    channel: str = ""
    sources: list[str] = field(default_factory=list)   # URLs/paths seen (informational)
    field_keys: list[str] = field(default_factory=list)  # for fuzzy re-identification
    geometry: list[str] = field(default_factory=list)    # quantised slot positions
    mappings: dict[str, dict[str, Any]] = field(default_factory=dict)
    fills: int = 0
    created: float = field(default_factory=time.time)
    updated: float = field(default_factory=time.time)

    def mapping_for(self, field_key: str) -> dict[str, Any] | None:
        return self.mappings.get(field_key)


class Library:
    def __init__(self, home: Path | str | None = None):
        self.home = Path(home) if home else default_home()
        self.facts_path = self.home / "facts.json"
        self.memory_dir = self.home / "form-memory"
        self.index_path = self.home / "index.json"
        self.runs_dir = self.home / "runs"
        self.home.mkdir(parents=True, exist_ok=True)
        try:
            os.chmod(self.home, 0o700)
        except OSError:
            pass
        self._facts: dict[str, Fact] = {}
        self._load_facts()

    # ---------------- facts ----------------

    def _load_facts(self) -> None:
        raw = _read_json(self.facts_path, {"schema": SCHEMA_VERSION, "facts": {}})
        if raw.get("schema", SCHEMA_VERSION) > SCHEMA_VERSION:
            raise LibraryCorrupt(
                f"facts.json schema {raw['schema']} is newer than this Forma ({SCHEMA_VERSION})"
            )
        self._facts = {k: Fact(**v) for k, v in raw.get("facts", {}).items()}

    def _save_facts(self) -> None:
        _atomic_write_json(
            self.facts_path,
            {
                "schema": SCHEMA_VERSION,
                "facts": {k: asdict(v) for k, v in sorted(self._facts.items())},
            },
        )

    def get_fact(self, key: str) -> Fact | None:
        return self._facts.get(key)

    def all_facts(self) -> dict[str, Fact]:
        return dict(self._facts)

    def put_fact(
        self,
        key: str,
        value: Any,
        *,
        label: str = "",
        confidence: float = 0.9,
        source: str = "interview",
        tags: list[str] | None = None,
    ) -> Fact:
        """Insert or supersede. A correction bumps version and keeps bounded history."""
        key = normalize_key(key)
        existing = self._facts.get(key)
        if existing is None:
            fact = Fact(
                key=key, value=value, label=label or key, confidence=confidence,
                source=source, tags=tags or [],
            )
        elif existing.value == value:
            # dedup: same value re-asserted only raises confidence, no new version
            fact = existing
            fact.confidence = max(fact.confidence, confidence)
            fact.updated = time.time()
            if label:
                fact.label = label
        else:
            fact = existing
            fact.history.insert(
                0, {"value": fact.value, "version": fact.version, "retired": time.time()}
            )
            del fact.history[MAX_HISTORY:]
            fact.value = value
            fact.version += 1
            fact.confidence = confidence
            fact.source = source
            fact.uses = 0          # a corrected fact must re-earn "confirmed"
            fact.updated = time.time()
            if label:
                fact.label = label
        self._facts[key] = fact
        self._save_facts()
        return fact

    def touch_fact(self, key: str) -> Fact | None:
        """Record that a fact was actually used in a fill (drives `confirmed`)."""
        fact = self._facts.get(key)
        if fact is None:
            return None
        fact.uses += 1
        fact.updated = time.time()
        self._save_facts()
        return fact

    def forget_fact(self, key: str) -> bool:
        if key in self._facts:
            del self._facts[key]
            self._save_facts()
            return True
        return False

    def prune(self, *, max_age_days: float = 730, min_confidence: float = 0.3) -> list[str]:
        """Bounded library, not a junk drawer: drop stale never-used low-confidence facts."""
        cutoff = time.time() - max_age_days * 86400
        dropped = [
            k for k, f in self._facts.items()
            if f.uses == 0 and f.confidence < min_confidence and f.updated < cutoff
        ]
        for k in dropped:
            del self._facts[k]
        if dropped:
            self._save_facts()
        return dropped

    # ---------------- form memory ----------------

    def _memory_path(self, fingerprint: str) -> Path:
        return self.memory_dir / f"{fingerprint}.json"

    def get_memory(self, fingerprint: str) -> FormMemory | None:
        raw = _read_json(self._memory_path(fingerprint), None)
        if raw is None:
            return None
        raw.pop("schema", None)
        return FormMemory(**raw)

    def save_memory(self, mem: FormMemory) -> None:
        mem.updated = time.time()
        payload = asdict(mem)
        payload["schema"] = SCHEMA_VERSION
        _atomic_write_json(self._memory_path(mem.fingerprint), payload)
        self._reindex(mem)

    def remember_mapping(
        self,
        fingerprint: str,
        field_key: str,
        *,
        fact_key: str | None,
        value: Any = None,
        label: str = "",
        corrected: bool = False,
        geo: list[float] | None = None,
    ) -> FormMemory:
        mem = self.get_memory(fingerprint) or FormMemory(fingerprint=fingerprint)
        entry = mem.mappings.get(field_key, {"hits": 0})
        entry.update(
            {
                "fact_key": fact_key,
                "label": label or entry.get("label", ""),
                "updated": time.time(),
                "hits": entry.get("hits", 0) + 1,
            }
        )
        if fact_key is None and value is not None:
            entry["literal"] = value
        if geo:
            # Remember WHERE this blank was, so a re-scan can find it again even
            # when OCR names it differently.
            entry["geo"] = list(geo)
        if corrected:
            entry["corrections"] = entry.get("corrections", 0) + 1
        mem.mappings[field_key] = entry
        self.save_memory(mem)
        return mem

    # ---------------- index (a pointer file, never the truth) ----------------

    def _reindex(self, mem: FormMemory) -> None:
        idx = _read_json(self.index_path, {"schema": SCHEMA_VERSION, "forms": {}})
        idx.setdefault("forms", {})[mem.fingerprint] = {
            "name": mem.name,
            "channel": mem.channel,
            "sources": mem.sources[-5:],
            "fills": mem.fills,
            "updated": mem.updated,
        }
        _atomic_write_json(self.index_path, idx)

    def index(self) -> dict[str, Any]:
        return _read_json(self.index_path, {"schema": SCHEMA_VERSION, "forms": {}})

    def rebuild_index(self) -> int:
        """The index is derived; if a human edits files by hand, rebuild from truth."""
        forms: dict[str, Any] = {}
        if self.memory_dir.exists():
            for p in sorted(self.memory_dir.glob("*.json")):
                mem = self.get_memory(p.stem)
                if mem:
                    forms[mem.fingerprint] = {
                        "name": mem.name, "channel": mem.channel,
                        "sources": mem.sources[-5:], "fills": mem.fills,
                        "updated": mem.updated,
                    }
        _atomic_write_json(self.index_path, {"schema": SCHEMA_VERSION, "forms": forms})
        return len(forms)

    def find_form(self, needle: str) -> str | None:
        """Resolve a fingerprint prefix or a remembered name to a fingerprint."""
        forms = self.index().get("forms", {})
        if needle in forms:
            return needle
        hits = [fp for fp in forms if fp.startswith(needle)]
        if len(hits) == 1:
            return hits[0]
        low = needle.lower()
        named = [fp for fp, m in forms.items() if (m.get("name") or "").lower() == low]
        return named[0] if len(named) == 1 else None

    # ---------------- run log (audit; DESIGN §5) ----------------

    def log_run(self, record: dict[str, Any]) -> Path:
        self.runs_dir.mkdir(parents=True, exist_ok=True)
        stamp = time.strftime("%Y%m%dT%H%M%S", time.gmtime())
        path = self.runs_dir / f"{stamp}-{record.get('fingerprint','unknown')[:12]}.json"
        _atomic_write_json(path, record)
        return path


_KEY_RE = re.compile(r"[^a-z0-9._-]+")


def normalize_key(key: str) -> str:
    k = _KEY_RE.sub("_", key.strip().lower()).strip("_.")
    return k or "unnamed"
