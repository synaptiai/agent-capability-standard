"""The secret redactor (STANDARD v1.2 §6.7), against
``tests/conformance/secrets/redact.json``, which the TypeScript redactor
(``packages/acs-core/src/redact.ts``) reads too."""

from __future__ import annotations

import copy
import json
import re
import shutil
import subprocess
from pathlib import Path
from typing import Any

import pytest

from grounded_agency.state.evidence_store import EvidenceAnchor, plain
from grounded_agency.state.redaction import (
    DEFAULT_PATTERNS,
    DEFAULT_REDACTOR,
    MARKER,
    Redactor,
    holds_credential,
    holds_secret,
    redact,
    redact_text,
)

VECTORS = Path(__file__).resolve().parent / "conformance" / "secrets" / "redact.json"
DOC = json.loads(VECTORS.read_text(encoding="utf-8"))


def test_the_vector_file() -> None:
    assert DOC["standard"] == "1.2.0"
    assert DOC["status"] == "informative"
    names = [v["name"] for v in DOC["vectors"]]
    assert len(names) == len(set(names))
    # Non-ASCII text is written as escapes.
    assert VECTORS.read_text(encoding="utf-8").isascii()


def _kept_anchor(redactor: Redactor, data: dict[str, Any]) -> dict[str, Any]:
    """The anchor ``data`` as an evidence store keeps it, in its JSON form
    with its metadata (members that are None left out)."""
    anchor = redactor.redact_anchor(EvidenceAnchor.from_dict(data))
    out = {k: v for k, v in anchor.to_dict().items() if v is not None}
    if anchor.metadata:
        out["metadata"] = plain(anchor.metadata)
    return out


@pytest.mark.parametrize("vector", DOC["vectors"], ids=lambda v: v["name"])
def test_vector(vector: dict[str, Any]) -> None:
    redactor = Redactor(vector["secret_values"])
    given = copy.deepcopy(vector["input"])
    output, pointers = redactor.redact(given)
    if vector.get("anchor"):
        # Kept as an evidence anchor: no digest once it held a secret.
        assert redactor.redact_anchor_data(given) == (
            vector["expect"]["output"],
            vector["expect"]["pointers"],
        )
        output = _kept_anchor(redactor, given)
    assert output == vector["expect"]["output"]
    assert pointers == vector["expect"]["pointers"]
    # The value given is not modified.
    assert given == vector["input"]
    assert redactor.holds_secret(vector["input"]) == bool(pointers)
    # Redacting again changes nothing: the marker is not a secret.
    assert redactor.redact(output) == (output, [])
    if isinstance(vector["input"], str):
        assert redactor.redact_text(vector["input"]) == (output, bool(pointers))


def test_defaults() -> None:
    assert MARKER == "[REDACTED]"
    assert all("secret" in p.groupindex for p in DEFAULT_PATTERNS)
    assert redact_text("password=hunter22") == ("password=[REDACTED]", True)
    assert redact({"a": "plain"}) == ({"a": "plain"}, [])
    assert holds_secret(["x", "Bearer abcdefgh12345678"])
    assert not holds_secret([1, None, True])
    assert DEFAULT_REDACTOR.redact_text("nothing here") == ("nothing here", False)


def test_registered_values() -> None:
    r = Redactor()
    r.add_secret("abc")  # shorter than four characters: ignored
    r.add_secret("hunter")
    r.add_secret("hunter22")
    # The longest first, so a value that holds another is replaced whole.
    assert r.redact_text("hunter22 and hunter") == ("[REDACTED] and [REDACTED]", True)
    assert r.redact_text("abc") == ("abc", False)
    with pytest.raises(TypeError):
        r.add_secret(1234)  # type: ignore[arg-type]
    # A redactor's values are its own.
    assert DEFAULT_REDACTOR.redact_text("hunter22") == ("hunter22", False)


def test_a_text_found_clean_is_read_again_once_a_value_or_pattern_is_added() -> None:
    """A short text a redactor found clean is not read again (an evidence
    store redacts the same member names in every anchor it keeps), until a
    registered value or an included pattern could find a secret in it."""
    r = Redactor()
    assert r.redact_text("deploy hunter22") == ("deploy hunter22", False)
    assert r.redact({"hunter22": 1}) == ({"hunter22": 1}, [])
    r.add_secret("hunter22")
    assert r.redact_text("deploy hunter22") == ("deploy [REDACTED]", True)
    assert r.redact({"hunter22": 1}) == ({"[REDACTED]": 1}, ["/[REDACTED]"])
    assert r.redact_text("pin 1234") == ("pin 1234", False)
    r.include(Redactor(patterns=[re.compile(r"pin (?P<secret>\d{4})")]))
    assert r.redact_text("pin 1234") == ("pin [REDACTED]", True)
    # A text that held a secret is read every time.
    assert r.redact_text("pin 1234") == ("pin [REDACTED]", True)


def test_patterns_name_their_secret() -> None:
    with pytest.raises(ValueError, match="secret"):
        Redactor(patterns=[re.compile("token")])
    only = Redactor(patterns=[re.compile(r"pin (?P<secret>\d{4})")])
    assert only.redact_text("pin 1234, password=hunter22") == (
        "pin [REDACTED], password=hunter22",
        True,
    )


# The forms of a registered value, in order; packages/acs-core's
# test/redact.test.ts pins the same list for encodedForms.
_FORMS_PINNED = json.loads(
    r"""["p@ss/w~rd é!\"", "p@ss/w~rd é!\\\"", "p@ss/w~rd \\u00e9!\\\"", "p@ss\\/w~rd é!\\\"", "p@ss\\/w~rd \\u00e9!\\\"", "p@ss/w~rd é!\\\\\\\"", "p@ss/w~rd \\\\u00e9!\\\\\\\"", "p@ss/w~rd \\u00e9!\\u0022", "p@ss/w~rd \\u00E9!\\u0022", "p@ss/w~rd \\\\u00e9!\\\\u0022", "p@ss/w~rd \\\\u00E9!\\\\u0022", "p%40ss%2Fw~rd%20%C3%A9%21%22", "p%40ss/w~rd%20%C3%A9%21%22", "p%40ss%2Fw~rd%20%C3%A9!%22", "p%40ss%2Fw~rd+%C3%A9%21%22", "p%40ss%2Fw%7Erd+%C3%A9%21%22", "p%40ss%2fw~rd%20%c3%a9%21%22", "p%40ss/w~rd%20%c3%a9%21%22", "p%40ss%2fw~rd%20%c3%a9!%22", "p%40ss%2fw~rd+%c3%a9%21%22", "p%40ss%2fw%7erd+%c3%a9%21%22"]"""
)


def test_registered_values_in_the_forms_text_carries_them() -> None:
    """A registered value is replaced as it is, JSON-escaped and
    percent-encoded (security round 1, batch 8): the forms the standard
    library's encoders give are among those registered, and the order is
    the TypeScript redactor's."""
    import urllib.parse

    from grounded_agency.state.redaction import encoded_forms

    value = 'p@ss/w~rd \u00e9!"'
    forms = encoded_forms(value)
    assert forms == _FORMS_PINNED
    for encoded in (
        json.dumps(value)[1:-1],
        json.dumps(value, ensure_ascii=False)[1:-1],
        json.dumps(json.dumps(value)[1:-1])[1:-1],
        json.dumps(json.dumps(value, ensure_ascii=False)[1:-1], ensure_ascii=False)[
            1:-1
        ],
        urllib.parse.quote(value, safe=""),
        urllib.parse.quote(value),
        urllib.parse.quote_plus(value, safe=""),
        urllib.parse.urlencode({"k": value})[2:],
    ):
        assert encoded in forms, encoded
        assert Redactor([value]).redact_text(f"x={encoded};") == (f"x={MARKER};", True)
        assert Redactor([value]).holds_credential({"note": f"x={encoded}"})
    # A value with a lone surrogate has no UTF-8: its JSON forms only (.NET
    # writes the escape in upper-case hex).
    assert encoded_forms("ab\ud800cd") == [
        "ab\ud800cd",
        "ab\\ud800cd",
        "ab\\\\ud800cd",
        "ab\\uD800cd",
        "ab\\\\uD800cd",
    ]
    # A value of letters and digits has one form.
    assert encoded_forms("s3cr3tValue") == ["s3cr3tValue"]


@pytest.mark.parametrize(
    "encoded",
    [
        # Go's encoding/json: & < > (kubectl, docker, gh, terraform).
        "Zq8\\u0026mK\\u003c41\\u003epX'+w==",
        # Gson: also = and '.
        "Zq8\\u0026mK\\u003c41\\u003epX\\u0027+w\\u003d\\u003d",
        # .NET's System.Text.Json: also ' and +, in upper-case hex.
        "Zq8\\u0026mK\\u003C41\\u003EpX\\u0027\\u002Bw==",
        # Go's form inside JSON text inside a JSON string.
        "Zq8\\\\u0026mK\\\\u003c41\\\\u003epX'+w==",
    ],
    ids=["go", "gson", "dotnet", "go_twice"],
)
def test_a_registered_value_is_replaced_as_html_safe_encoders_write_it(
    encoded: str,
) -> None:
    """A registered value is replaced, and refused, as encoders that keep
    JSON safe inside HTML write it (security round 5, batch 6: the
    registered value was kept whenever it held &, <, >, ', + or =, since
    only the Python and JavaScript JSON forms were registered)."""
    from grounded_agency.state.redaction import encoded_forms

    value = "Zq8&mK<41>pX'+w=="
    assert encoded in encoded_forms(value)
    redactor = Redactor([value])
    text = f'terraform output failed: {{"db_conn":{{"value":"{encoded}"}}}}'
    assert redactor.redact_text(text) == (
        'terraform output failed: {"db_conn":{"value":"[REDACTED]"}}',
        True,
    )
    assert redactor.holds_credential({"note": text})
    assert not Redactor().holds_credential({"note": text})


def test_pointers_escape_and_tuples() -> None:
    value = {"a~b": ("Bearer abcdefgh12345678",), "c": {"client_secret": "s3cr3t!"}}
    output, pointers = redact(value)
    assert output == {"a~b": ["Bearer [REDACTED]"], "c": {"client_secret": MARKER}}
    assert pointers == ["/a~0b/0", "/c/client_secret"]


# Runs a pattern could read again from each of their positions: a URL
# scheme's characters, JWT starts (`eyJ`, after `-`), PEM headers with no end,
# base64url and hex text. Each took minutes or more at 1 MB before the
# patterns read a run once (security round 1, batch 5).
_LONG_RUNS = [
    "a.",
    "a-",
    "a+",
    "f0",
    "x",
    "eyJ",
    "eyJ-",
    "a-eyJ",
    "eyJaaaaaaaa.",
    "-----BEGIN PRIVATE KEY-----",
    "-----BEGIN RSA PRIVATE KEY-----x",
    "-----BEGIN PGP PRIVATE KEY BLOCK-----",
    "a://b:",
    # Pairs and tuples in text (security round 1, batch 6): an attempt
    # starts at each quote or bracket and reads to the next one.
    '"x',
    '"token", "',
    "['token', '",
    '"cookie", "value": "Basic ',
    '["',
    # Escaped quotes, empty userinfo users and command options (security
    # round 1, batch 8): a run of backslashes is read once, and an option's
    # attempt starts at its dashes.
    "\\",
    "password=\\",
    '\\"token\\", \\"value\\": \\"',
    '[\\"token\\", \\"',
    "a://:",
    "-u ",
    "'-u', '",
    "-ua:",
    "--a-",
    "--password ",
    "--password --",
    # A user option's name, read for at most 256 characters: `.-u` starts
    # an attempt at each of its positions, each read to the run's end
    # (security round 4, batch 1: 48 s at 200 KB before).
    ".-u",
    ".-U=",
    "!-u ",
    # Quoted values read to their closing quote, whitespace and all: a run
    # ends at the next quote of its kind or a line break, and a run with no
    # closing quote is read once more as an unquoted value (security round
    # 1, batch 8's verification).
    'password: "a ',
    "password='a password=\"a ",
    'password: "\\ ',
    "password='\\\"a ",
    '"cookie", "value": "a ',
    "['token', 'a ",
    "-u 'a:b ",
    '--password "a ',
    # Authorization headers with any scheme, quoted or not (security round
    # 4, batch 5): an attempt starts at the header's name, or at the start of
    # a run of backslashes before its quote.
    "authorization: a b ",
    '"authorization: a',
    '\\"authorization: ',
    'authorization: "a ',
    "['authorization', 'a ",
    # Cookie headers, curl's cookie option, netrc entries, the JSON escapes
    # of quotes and slashes, and words after a quote's escape (security
    # round 5, batch 6): an attempt starts at a header's name, an option's
    # dashes, a netrc keyword or a quote, and reads to the next quote, blank
    # or line end.
    "cookie: a ",
    "set-cookie:",
    '"cookie": "a ',
    "'cookie: a ",
    "cookie=a ",
    ".-b",
    "-b 'a ",
    "--cookie a",
    "-ba",
    "login a ",
    "machine password ",
    "\\u0022",
    "\\u0022a",
    "password\\u0022:\\u0022a ",
    "[\\u0022token\\u0022, \\u0022",
    "a:\\/\\/b:",
    "token\\u003d",
    "\\/",
    # Prefix-shaped tokens start after `_` and `-` as well (not after an
    # ASCII letter or digit), and a JWT's run is read to its first `eyJ`
    # after `_` or `-`; a signed URL's signature is read after `?` or `&`
    # in any of their forms, and its value stops at each.
    "_eyJ",
    "a_eyJ",
    "_eyJ-",
    "eyJ_",
    "_ghp_",
    "_github_pat_",
    "_sk-",
    "-sk-a",
    "_xoxb-",
    "_AKIA",
    "_glpat-",
    "_SG.a",
    "&sig=",
    "?sig=a",
    "&sig=a%3F",
    "?Signature=a%26",
    "?Signature=\\/",
    "&X-Amz-Signature=",
    "%3FX-Goog-Signature%3D",
    "\\u0026sig\\u003da",
]


@pytest.mark.parametrize("unit", _LONG_RUNS)
def test_a_long_text_is_read_in_time_in_proportion_to_its_length(unit: str) -> None:
    import time

    from grounded_agency.state.redaction import holds_credential

    text = (unit * (1_000_000 // len(unit) + 1))[:1_000_000]
    started = time.perf_counter()
    holds_credential({"data": text})
    redact_text(text)
    holds_secret({"data": text})
    # About 1 s here; the old patterns took 20 s at 100 KB.
    assert time.perf_counter() - started < 20


# A text that opens a quoted value and never closes it (on one line): the
# run is read to its end once for the quoted reading and once more as an
# unquoted value, not again from each of its positions.
_UNCLOSED_QUOTES = [
    ('password: "', "a "),
    ("password: '", 'password: "a '),
    ('"passphrase": "', "\\ "),
    ("['cookie', \"", "a ; "),
    ("-u 'a:", "b c "),
    ('--password "', "x\\y "),
    ('"Authorization: ', "a "),
    ('Authorization: "', "a b "),
    # A run of blanks after a quoted header line's colon, read once (security
    # round 5, batch 6: 67 s for 40 KB, each blank read again to the run's
    # end before), and a Cookie header's the same way.
    ('"Authorization:', " "),
    ('"Authorization: Basic', " "),
    ("'Cookie:", " "),
    ('"Cookie": "', "a; "),
    ("Cookie: a", " "),
    ("-b '", "a=b "),
    ("password\\u0022: \\u0022", "a "),
    # An unquoted credential value read to a blank or a quote, `&`, `,` and
    # `;` within it, a run of them read once (security round 11), and the
    # HTML character reference that may end it.
    ("password=", ",;"),
    ("password=a", "&a"),
    ("password=a", ",;a"),
    ("token=a", "&amp;"),
    ("token=a", "&quot"),
    # A Cookie header's value continued on the next line (obs-fold), and
    # line breaks that continue nothing (security round 11).
    ("Cookie: a=b", "\r\n c=d"),
    ("cookie=a", "\n\t"),
    ("Cookie: a", "\n"),
]


@pytest.mark.parametrize(("prefix", "tail"), _UNCLOSED_QUOTES)
def test_a_quoted_value_with_no_closing_quote_is_read_in_linear_time(
    prefix: str, tail: str
) -> None:
    import time

    from grounded_agency.state.redaction import holds_credential

    text = (prefix + tail * (1_000_000 // len(tail) + 1))[:1_000_000]
    started = time.perf_counter()
    holds_credential({"data": text})
    redact_text(text)
    holds_secret({"data": text})
    assert time.perf_counter() - started < 20


def test_a_quoted_credential_value_is_replaced_whole() -> None:
    # A passphrase's later words are no longer kept (security round 1,
    # batch 8's verification: only its first word was replaced).
    text = 'ValueError: bad config {"passphrase": "correct horse battery staple"}'
    assert redact_text(text) == (
        'ValueError: bad config {"passphrase": "[REDACTED]"}',
        True,
    )
    # The refusal rule is unchanged: prose with a quoted phrase passes.
    from grounded_agency.state.redaction import holds_credential

    assert not holds_credential('token: "rotate monthly"')


def test_the_patterns_read_a_run_once_and_match_as_before() -> None:
    # A JWT starts at a word boundary: the run's start or after `-`.
    assert redact_text("abc-eyJhbGciOi.eyJzdWIi.sig1") == ("abc-[REDACTED]", True)
    assert redact_text("aeyJhbGciOi.eyJzdWIi.sig1") == (
        "aeyJhbGciOi.eyJzdWIi.sig1",
        False,
    )
    assert redact_text("aeyJ-eyJhbGciOi.x.y") == ("aeyJ-[REDACTED]", True)
    # A PEM header with no end: the rest of the text is replaced, since an
    # excerpt of a key keeps its body (security round 4, batch 5: nothing
    # was replaced), and a key after it ...
    assert redact_text("-----BEGIN PRIVATE KEY----- x") == (
        "-----BEGIN PRIVATE KEY-----[REDACTED]",
        True,
    )
    # ... is read as before, from the first header to the first end.
    two = "-----BEGIN PRIVATE KEY-----a-----BEGIN PRIVATE KEY-----b-----END PRIVATE KEY-----"
    assert redact_text(two) == (
        "-----BEGIN PRIVATE KEY-----[REDACTED]-----END PRIVATE KEY-----",
        True,
    )
    # A URL's scheme is a run of scheme characters holding a letter, read
    # from its start, so a scheme inside a word is read too.
    assert redact_text("x_https://deploy:hunter22@h") == (
        "x_https://deploy:[REDACTED]@h",
        True,
    )
    assert redact_text("1.2+https://deploy:hunter22@h") == (
        "1.2+https://deploy:[REDACTED]@h",
        True,
    )
    assert redact_text("12://deploy:hunter22@h") == ("12://deploy:hunter22@h", False)


# ---------------------------------------------------------------------------
# Where the SDK applies the redactor (STANDARD v1.2 §6.7)
# ---------------------------------------------------------------------------


def test_redact_anchor() -> None:
    from grounded_agency.state.evidence_store import EvidenceAnchor

    redactor = Redactor(["s3cr3t-value"])
    clean = EvidenceAnchor(ref="file:a", kind="file", timestamp=None)
    assert redactor.redact_anchor(clean) is clean
    dirty = EvidenceAnchor(
        ref="https://u:s3cr3t-value@example.org/",
        kind="url",
        timestamp=None,
        metadata={"header": "Authorization: Bearer abcdefghijkl"},
        excerpt="the key is s3cr3t-value",
    )
    out = redactor.redact_anchor(dirty)
    text = json.dumps({**out.to_dict(), "metadata": out.metadata})
    assert "s3cr3t-value" not in text and "abcdefghijkl" not in text
    # The caller's anchor is not changed.
    assert "s3cr3t-value" in dirty.ref


def test_coordination_audit_log_redacts_details() -> None:
    from grounded_agency.coordination.audit import CoordinationAuditLog

    log = CoordinationAuditLog(redactor=Redactor(["s3cr3t-value"]))
    event = log.record(
        "delegation",
        "a",
        ["b"],
        details={"note": "use s3cr3t-value", "api_key": "abcdefgh1234"},
    )
    text = json.dumps(event.to_action_record())
    assert "s3cr3t-value" not in text and "abcdefgh1234" not in text
    assert MARKER in text


def test_coordination_audit_log_redacts_every_member() -> None:
    """Not only ``details``: the record's ``intent``, its
    ``details.evidence_refs`` and the event's own members are redacted too
    (§6.7), in the event, its ``to_dict`` and its action record."""
    from grounded_agency.coordination.audit import CoordinationAuditLog

    log = CoordinationAuditLog(redactor=Redactor(["s3cr3t-value"]))
    key = "AKIAABCDEFGHIJKLMNOP"
    url = "https://api.example.com/report?access_token=Hunter2SuperSecret99"
    event = log.record(
        "rotation token=abcd1234efgh",
        "agent s3cr3t-value",
        ["worker password=hunter22"],
        capability_id="audit",
        details={"note": "plain"},
        evidence_refs=[url, "file:report.txt"],
        intent=f"rotated deploy key {key}",
    )
    for text in (
        json.dumps(event.to_action_record()),
        json.dumps(event.to_dict()),
        json.dumps(log.export_action_records()),
        json.dumps(log.to_list()),
        repr(event),
    ):
        for secret in (
            key,
            "Hunter2SuperSecret99",
            "abcd1234efgh",
            "s3cr3t-value",
            "hunter22",
        ):
            assert secret not in text
    assert event.intent == f"rotated deploy key {MARKER}"
    assert event.evidence_refs == (
        f"https://api.example.com/report?access_token={MARKER}",
        "file:report.txt",
    )
    # A value that holds no secret is kept as given.
    plain_event = log.record("delegation", "a", ["b"], evidence_refs=["file:x"])
    assert plain_event.to_dict()["evidence_refs"] == ["file:x"]
    assert plain_event.to_action_record()["intent"] == "delegation"


def test_coordination_records_redact_intent_and_evidence_refs() -> None:
    """Through the layer's own writers: an ``audit`` step's event intent (or
    event type), a shared anchor's ref and a delegate's anchor refs reach
    the action record redacted, as ``details`` already were."""
    from grounded_agency.capabilities.registry import CapabilityRegistry
    from grounded_agency.coordination.audit import CoordinationAuditLog
    from grounded_agency.coordination.evidence_bridge import (
        CrossAgentEvidenceBridge,
    )
    from grounded_agency.coordination.orchestrator import OrchestrationRuntime
    from grounded_agency.coordination.registry import AgentRegistry
    from grounded_agency.state.evidence_store import EvidenceAnchor, EvidenceStore
    from grounded_agency.workflows.engine import WorkflowStep

    ontology = str(
        Path(__file__).resolve().parents[1] / "schemas" / "capability_ontology.yaml"
    )
    key = "AKIAABCDEFGHIJKLMNOP"

    # The audit step: the event's intent, then its event type.
    runtime = OrchestrationRuntime(CapabilityRegistry(ontology))
    step = WorkflowStep(capability="audit", purpose="Record the rotation.")
    for event in (
        {"intent": f"rotated deploy key {key}", "event_type": "key_rotation"},
        {"event_type": "login with password=Sup3rS3cret!"},
    ):
        result = runtime.execute_workflow_step(step, {"event": event})
        record = result.output["record"]
        assert MARKER in record["intent"]
    text = json.dumps(runtime.audit_log.export_action_records()) + json.dumps(
        runtime.audit_log.to_list()
    )
    assert key not in text and "Sup3rS3cret!" not in text

    # Evidence shared between agents.
    secret = "Hunter2SuperSecret99"
    agents = AgentRegistry(CapabilityRegistry(ontology))
    agents.register("a1", {"retrieve"}, trust_score=0.9)
    agents.register("a2", {"retrieve"}, trust_score=0.9)
    log = CoordinationAuditLog()
    bridge = CrossAgentEvidenceBridge(agents, EvidenceStore(), log)
    bridge.share_evidence(
        EvidenceAnchor(
            ref=f"https://api.example.com/report?access_token={secret}",
            kind="url",
            timestamp="2026-11-01T00:00:00Z",
        ),
        "a1",
        ["a2"],
    )
    record = log.export_action_records()[0]
    assert record["details"]["evidence_refs"] == [record["details"]["evidence_ref"]]
    assert secret not in json.dumps(log.export_action_records()) + json.dumps(
        log.to_list()
    )

    # A delegate's anchors, at the task's completion.
    runtime = OrchestrationRuntime(CapabilityRegistry(ontology))
    runtime.register_agent("w1", {"retrieve"}, trust_score=0.9)
    task = runtime.delegation.delegate(
        description="fetch report",
        required_capabilities=["retrieve"],
        target_agent_id="w1",
        input_data={},
    )
    presigned = (
        "https://bucket.s3.amazonaws.com/r.csv?X-Amz-Credential="
        f"{key}%2F20261117&X-Amz-Signature=" + "a" * 64
    )
    runtime.delegation.complete_task(
        task.task_id,
        {"ok": True},
        [EvidenceAnchor(ref=presigned, kind="url", timestamp="2026-11-17T00:00:00Z")],
    )
    records = runtime.audit_log.export_action_records()
    [done] = [r for r in records if r["intent"] == "task_complete"]
    assert any(
        f"X-Amz-Credential={MARKER}" in r for r in done["details"]["evidence_refs"]
    )
    assert key not in json.dumps(records)


_INQUIRE_TOKEN = "ghp_Ab3dE5gH7jK9mN1pQ3sT5vW7yZ9aB1cD3eF5"
_INQUIRE_BODY = "MIIEowIBAAKCAQEAu1SU1LfVLPHCozMxH2Mo4lgOEePzNm0tRgeLezV6ffAt0gunVTLw"
_INQUIRE_SEED = "MC4CAQAwBQYDK2VwBCIEIGp3Xq9Lw2Zr7Tn4Ks8Vd1Fh6Yj0Mb5Nc3Pe9Rg2Uk7Wa"
_ASK = "which repo should I push to? "


@pytest.mark.parametrize(
    ("ambiguous_input", "fragment"),
    [
        # A token whose start the old 200-character cut kept, with 29 and
        # 34 of its 40 characters (the second: all of its random part).
        (_ASK + "x" * 141 + " " + _INQUIRE_TOKEN, _INQUIRE_TOKEN[4:20]),
        (_ASK + "x" * 136 + " " + _INQUIRE_TOKEN, _INQUIRE_TOKEN[4:20]),
        # A key whose end line the cut removed.
        (
            "use this deploy key? -----BEGIN RSA PRIVATE KEY-----\n"
            + (_INQUIRE_BODY + "\n") * 20
            + "-----END RSA PRIVATE KEY-----\n",
            _INQUIRE_BODY[:24],
        ),
        # A short key whose whole body the cut kept, but not its end line.
        (
            "x" * 95
            + " -----BEGIN PRIVATE KEY-----\n"
            + _INQUIRE_SEED
            + "\n-----END PRIVATE KEY-----\n",
            _INQUIRE_SEED[20:],
        ),
    ],
    ids=["token_29", "token_34", "rsa_key", "short_key"],
)
def test_an_inquire_steps_input_is_redacted_whole(
    ambiguous_input: str, fragment: str
) -> None:
    """The orchestrator records an inquire step's ambiguous input whole, in
    the anchor's metadata and the audit event, which redact it: a cut
    before their redaction kept the part of a token or a key their
    patterns no longer matched (STANDARD v1.2 §6.7; security round 4,
    batch 6), as task_goal is kept whole."""
    from grounded_agency.capabilities.registry import CapabilityRegistry
    from grounded_agency.coordination.orchestrator import OrchestrationRuntime
    from grounded_agency.state.evidence_store import EvidenceStore
    from grounded_agency.workflows.engine import WorkflowStep

    assert fragment not in DEFAULT_REDACTOR.redact_text(ambiguous_input)[0]
    ontology = str(
        Path(__file__).resolve().parents[1] / "schemas" / "capability_ontology.yaml"
    )
    store = EvidenceStore()
    runtime = OrchestrationRuntime(CapabilityRegistry(ontology), evidence_store=store)
    step = WorkflowStep(capability="inquire", purpose="Clarify the request.")
    result = runtime.execute_workflow_step(step, {"ambiguous_input": ambiguous_input})
    kept = json.dumps(list(store.export())) + json.dumps(
        [
            runtime.audit_log.to_list(),
            runtime.audit_log.export_action_records(),
            result.output["evidence_anchors"],
        ]
    )
    assert fragment not in kept
    assert MARKER in kept


def test_runner_redacts_a_host_exception(tmp_path: Path) -> None:
    """A host's exception becomes the step's Error message, redacted: the
    failed step's message and the trace hold the marker, not the token."""
    from grounded_agency.workflows import Host, WorkflowEngine, WorkflowRunner

    root = Path(__file__).resolve().parents[1]

    class Failing(Host):
        def now_ms(self) -> int:
            return 1_000

        def invoke_capability(self, action: dict[str, Any]) -> dict[str, Any]:
            raise RuntimeError("token=abcd1234")

    catalog = tmp_path / "catalog.yaml"
    catalog.write_text(
        "# Standard version: 1.1.0\n"
        "w:\n"
        "  goal: g\n"
        "  risk: low\n"
        "  steps:\n"
        "  - capability: retrieve\n"
        "    purpose: p\n"
        "    store_as: r\n"
        "    input_bindings: {target: t}\n"
    )
    engine = WorkflowEngine(
        str(root / "schemas" / "capability_ontology.yaml"), schema_root=str(root)
    )
    engine.load_catalog(catalog)
    result = WorkflowRunner(engine).run("w", {}, Failing())
    assert result.code == "R402"
    trace = json.dumps(result.trace)
    assert "abcd1234" not in result.message and "abcd1234" not in trace
    assert MARKER in result.message and MARKER in trace


def _read_call(content: str) -> dict[str, Any]:
    return {
        "tool_name": "Read",
        "tool_input": {"file_path": "creds.txt"},
        "tool_response": content,
    }


@pytest.mark.parametrize(
    "content, secret",
    [
        ("AKIAABCDEFGHIJKLMNOP", True),
        ("s3cr3t-value", True),
        ("hello, world", False),
    ],
)
def test_collector_omits_the_digest_of_a_secret(content: str, secret: bool) -> None:
    """A digest of a whole response that is, or holds, a secret could be
    inverted by guessing: the collector keeps none, and says why."""
    import asyncio
    import hashlib

    from grounded_agency.hooks.evidence_collector import create_evidence_collector
    from grounded_agency.state.evidence_store import EvidenceStore

    store = EvidenceStore(redactor=Redactor(["s3cr3t-value"]))
    hook = create_evidence_collector(store)
    asyncio.run(hook(_read_call(content), "r1", None))
    (tool,) = [r.anchor for r in store.records() if r.anchor.ref.startswith("tool:")]
    if secret:
        assert tool.digest is None
        assert tool.metadata["digest_omitted"] == "secret"
    else:
        expected = "sha256:" + hashlib.sha256(content.encode()).hexdigest()
        assert tool.digest == expected
        assert "digest_omitted" not in tool.metadata
    exported = json.dumps(list(store.export()))
    assert "AKIAABCDEFGHIJKLMNOP" not in exported and "s3cr3t-value" not in exported


def test_no_digest_of_a_response_holding_a_registered_number() -> None:
    """A registered PIN given as a number in a response: no digest of it
    is kept, as of its string form, and an anchor citing it loses its own
    (§6.7; security round 4, batch 5): a digest of a short PIN is inverted
    by guessing."""
    from grounded_agency.hooks.evidence_collector import response_digest

    redactor = Redactor(["4821"])
    assert response_digest({"pin": 4821}, redactor) is None
    assert response_digest({"pin": "4821"}, redactor) is None
    assert response_digest({"pin": 1234}, redactor) is not None
    anchor = {
        "ref": "tool:verify:call-3",
        "kind": "tool",
        "digest": "sha256:" + "0" * 64,
        "metadata": {"pin": 4821},
    }
    assert redactor.redact_anchor_data(anchor) == (
        {
            "ref": "tool:verify:call-3",
            "kind": "tool",
            "metadata": {"pin": MARKER, "digest_omitted": "secret"},
        },
        ["/metadata/pin"],
    )


# ---------------------------------------------------------------------------
# The layer refuses persist and audit data that holds a credential
# (§5.18.10) and redacts what it records
# ---------------------------------------------------------------------------

CREDENTIALS = json.loads(
    (VECTORS.parent / "credentials.json").read_text(encoding="utf-8")
)
"""``tests/conformance/secrets/credentials.json``: the refusal rule's
vectors, which ``packages/acs-core`` and ``hooks/secret_scan.sh``
(``tests/test_skill_hooks.py``) run too."""
_TEXT = [
    v
    for v in CREDENTIALS["vectors"]
    if isinstance(v["input"], str) and not v["secret_values"]
]
BLOCKED = [v["input"] for v in _TEXT if v["expect"]["holds"]]
ALLOWED = [v["input"] for v in _TEXT if not v["expect"]["holds"]]


def test_the_credential_vector_file() -> None:
    assert CREDENTIALS["standard"] == "1.2.0"
    assert CREDENTIALS["status"] == "informative"
    names = [v["name"] for v in CREDENTIALS["vectors"]]
    assert len(names) == len(set(names))
    assert BLOCKED and ALLOWED


# Provider token shapes that secret scanning acts on: a host's push
# protection refuses a push holding one, and the providers revoke tokens
# found in public code. The vector files hold examples of each, written with
# one character as a JSON \u escape (their descriptions say so).
_SCANNED_TOKEN_SHAPES = {
    "Discord bot token": re.compile(
        r"[MNO][A-Za-z0-9_-]{23,25}\.[A-Za-z0-9_-]{6}\.[A-Za-z0-9_-]{27,}"
    ),
    "Stripe live key": re.compile(r"[rs]k_live_[0-9A-Za-z]{10,}"),
    "Slack webhook URL": re.compile(
        r"hooks\.slack\.com/(?:services|workflows)/T[A-Za-z0-9]+/B[A-Za-z0-9]+/"
        r"[A-Za-z0-9]+"
    ),
}


@pytest.mark.parametrize("name", ["redact.json", "credentials.json"])
def test_the_vector_files_hold_no_raw_provider_token(name: str) -> None:
    raw = (VECTORS.parent / name).read_text(encoding="utf-8")
    decoded = json.dumps(json.loads(raw), ensure_ascii=False)
    for shape, pattern in _SCANNED_TOKEN_SHAPES.items():
        assert not pattern.search(raw), f"{name}: a raw {shape}"
        # The decoded vectors still hold the shape they test.
        assert pattern.search(decoded), f"{name}: no {shape} once decoded"


@pytest.mark.parametrize("vector", CREDENTIALS["vectors"], ids=lambda v: v["name"])
def test_holds_credential_vector(vector: dict[str, Any]) -> None:
    redactor = Redactor(vector["secret_values"])
    expected = vector["expect"]["holds"]
    assert redactor.holds_credential(vector["input"]) is expected
    if isinstance(vector["input"], str):
        wrapped = {"todos": [{"content": vector["input"]}]}
        assert redactor.holds_credential(wrapped) is expected


# What redaction keeps of a value the refusal rule recognises: only the two
# kinds a vector names in `kept_by_redaction` (both files' descriptions say
# why): a token glued to a letter or digit, and a private key's header line.
KEPT_BY_REDACTION = {"glued", "key_header"}


def _without_markers(value: Any) -> Any:
    """``value`` with each marker removed, so that what redaction kept, not
    the marker in a quoted value's place, is what the refusal rule reads."""
    if isinstance(value, str):
        return value.replace(MARKER, "")
    if isinstance(value, dict):
        return {_without_markers(k): _without_markers(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_without_markers(v) for v in value]
    return value


_AGREEMENT = [
    (name, v)
    for name, doc in (("redact.json", DOC), ("credentials.json", CREDENTIALS))
    for v in doc["vectors"]
]


@pytest.mark.parametrize(
    ("name", "vector"), _AGREEMENT, ids=[f"{n}:{v['name']}" for n, v in _AGREEMENT]
)
def test_redaction_replaces_what_the_refusal_rule_recognises(
    name: str, vector: dict[str, Any]
) -> None:
    """Redaction and refusal read one rule (STANDARD 1.2.0 §6.7): on every
    vector of both files, a value the refusal rule recognises is one
    redaction replaces, so the redacted value holds nothing the refusal rule
    recognises, unless the vector names one of the two kinds redaction keeps
    (``kept_by_redaction``)."""
    redactor = Redactor(vector["secret_values"])
    kept = vector.get("kept_by_redaction")
    assert kept is None or kept in KEPT_BY_REDACTION
    if not redactor.holds_credential(vector["input"]):
        assert kept is None, "a vector the refusal rule passes names nothing kept"
        return
    redacted, _ = redactor.redact(vector["input"])
    still = redactor.holds_credential(_without_markers(redacted))
    assert still is (kept is not None), redacted


# A list's flags (a command's arguments): the flags the option rules read in
# a command's text, each a whole item, and items that are not one. The
# value after each kind of flag holds a credential only read with the flag.
_FLAG_VALUES = {
    "user": "alice:" + "Sup3rS3cretPw",
    "cookie": "sid=" + "9f8e7d6c5b4a3f2e1d0c",
    "option": "S3cretPa" + "ssw0rdX",
}
LIST_FLAGS = {
    "-u": "user",
    "-U": "user",
    "--user": "user",
    "--proxy-user": "user",
    "-b": "cookie",
    "--cookie": "cookie",
    "--password": "option",
    "--PASSWORD": "option",
    "--db-password": "option",
    "--db_token": "option",
    "--api-key": "option",
    "--apikey": "option",
    "--my-api_key": "option",
    "--client-secret": "option",
    "--credential": "option",
    "--a1-b2-secret": "option",
}
NOT_LIST_FLAGS = [
    "-p",
    "-H",
    "--header",
    "--users",
    "--USER",
    "--Cookie",
    "-B",
    "-uu",
    "-u ",
    " -u",
    "--dbpassword",
    "---password",
    "--db--password",
    "--_password",
    "--db-password-",
    "x--password",
    "--tokens",
    "--credentials",
    "--passſword",
    "-",
    "--",
]


@pytest.mark.parametrize("flag", list(LIST_FLAGS))
def test_a_list_flag_is_read_with_the_item_after_it(flag: str) -> None:
    value = _FLAG_VALUES[LIST_FLAGS[flag]]
    assert not holds_credential({"argv": ["x", value]})
    assert holds_credential({"argv": ["x", flag, value]})
    # Nested, and in a tuple of the redactor's own (a Python caller's data).
    assert holds_credential({"a": [{"b": ("x", flag, value)}]})
    # Not when the value comes first or another item stands between.
    assert not holds_credential({"argv": [value, flag]})
    assert not holds_credential({"argv": [flag, "y", value]})


@pytest.mark.parametrize("flag", list(LIST_FLAGS))
def test_the_value_of_a_credential_option_is_secret(flag: str) -> None:
    """The string after an option named for a credential is a secret
    member's value (4 or more characters); a user or cookie option's is
    read by the text rules only."""
    option = LIST_FLAGS[flag] == "option"
    assert holds_credential({"argv": ["x", flag, "abcd"]}) is option
    assert not holds_credential({"argv": ["x", flag, "abc"]})
    out, pointers = redact({"argv": ["x", flag, "abcd", "abc"]})
    assert out["argv"][2] == ("[REDACTED]" if option else "abcd")
    assert pointers == (["/argv/2"] if option else [])


@pytest.mark.parametrize("item", NOT_LIST_FLAGS)
def test_other_items_are_not_read_with_the_item_after_them(item: str) -> None:
    for value in _FLAG_VALUES.values():
        assert not holds_credential({"argv": ["x", item, value]}), value


@pytest.mark.skipif(shutil.which("jq") is None, reason="needs jq")
def test_the_hooks_read_the_same_list_flags() -> None:
    """hooks/secret_member.jq (acs_flag, which the persist and audit hooks
    use) takes the same items for flags as the Python and TypeScript
    rules, and the same for options named for a credential
    (acs_credential_flag), whose next item is a secret member's value."""
    rule = (
        Path(__file__).resolve().parents[1] / "hooks" / "secret_member.jq"
    ).read_text(encoding="utf-8")
    items = [*LIST_FLAGS, *NOT_LIST_FLAGS]
    out = subprocess.run(
        ["jq", "-c", rule + "\n[.[] | [acs_flag, acs_credential_flag]]"],
        input=json.dumps(items),
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    assert dict(zip(items, json.loads(out), strict=True)) == {
        i: [i in LIST_FLAGS, LIST_FLAGS.get(i) == "option"] for i in items
    }


@pytest.mark.parametrize("text", BLOCKED)
def test_holds_credential_blocks(text: str) -> None:
    from grounded_agency.state.redaction import holds_credential

    assert holds_credential(text)
    assert holds_credential({"todos": [{"content": text}]})


@pytest.mark.parametrize("text", ALLOWED)
def test_holds_credential_lets_prose_pass(text: str) -> None:
    from grounded_agency.state.redaction import holds_credential

    assert not holds_credential(text)
    assert not holds_credential({"todos": [{"content": text}]})


@pytest.mark.parametrize(
    "data",
    [
        {"file": Path("ghp_" + "a" * 36)},
        {"password": Path("abc12345xyz9")},
        {"items": [b"password = 'hunter22xabc'"]},
    ],
    ids=["token_path", "path_under_password", "bytes"],
)
def test_holds_credential_reads_a_value_json_cannot_write(data: dict[str, Any]) -> None:
    """A value JSON has no form for (a path, bytes) is read as its str, as
    json.dumps(..., default=str) writes it: data is read one value at a
    time, and such a value is one."""
    from grounded_agency.state.redaction import holds_credential

    assert holds_credential(data)


# The forms the refusal rule reads and redaction does not: a long-prefix
# token glued after a letter or digit (`xghp_...`), and an AWS access key
# id with a letter or digit glued after it. No token starts, and no key id
# ends, there for redaction, and the refusal rule reads these prefixes
# anywhere. Each is pinned in both vector files: refused in
# credentials.json, kept as written in redact.json, and named there with
# `kept_by_redaction: glued` (a token glued after the percent escape of a
# letter or digit, `%41ghp_...`, among them).
_REFUSAL_ONLY = {v["input"] for v in _TEXT if v.get("kept_by_redaction") == "glued"}


def test_the_refusal_only_forms_are_the_glued_long_prefixes() -> None:
    """Every long-prefix family has its refusal-only vector; `sk-` has
    none, since neither rule reads it glued after a letter. An AWS access
    key id has one more, for a letter glued after it."""
    names = {v["name"] for v in _TEXT if v["input"] in _REFUSAL_ONLY}
    assert names == {
        "aws_key_id_glued_before_a_letter",
        "token_after_percent_escape_of_a_letter_or_digit_kept",
    } | {
        f"{family}_glued_after_a_letter"
        for family in (
            "aws_key_id",
            "github_token",
            "github_pat",
            "slack_token",
            "stripe_key",
            "google_api_key",
            "gitlab_token",
            "npm_token",
            "vault_token",
            "sendgrid_key",
            "jwt",
        )
    }


def test_what_a_refusal_recognises_the_redactor_redacts() -> None:
    """Every credential the refusal rule recognises in text is a secret the
    same layer redacts (§6.7), except the two kinds a vector names in
    `kept_by_redaction`: a key's opening line alone (the redactor replaces
    a key's body, and the line has none) and the glued forms of
    _REFUSAL_ONLY."""
    for vector in _TEXT:
        if not vector["expect"]["holds"] or vector.get("kept_by_redaction"):
            continue
        assert holds_secret(vector["input"]), vector["input"]


def _adapter(tmp_path: Path, **more: Any) -> Any:
    from grounded_agency import GroundedAgentAdapter, GroundedAgentConfig

    root = Path(__file__).resolve().parents[1]
    return GroundedAgentAdapter(
        GroundedAgentConfig(
            ontology_path=str(root / "schemas" / "capability_ontology.yaml"),
            checkpoint_dir=str(tmp_path / ".checkpoints"),
            **more,
        )
    )


def _todo(text: str) -> dict[str, Any]:
    return {
        "tool_name": "TodoWrite",
        "tool_input": {"todos": [{"content": text, "status": "pending"}]},
    }


@pytest.mark.parametrize("text", BLOCKED)
def test_layer_refuses_persist_data_that_holds_a_credential(
    tmp_path: Path, text: str
) -> None:
    import asyncio

    adapter = _adapter(tmp_path)
    hook = adapter._make_pretooluse_safety_hook()
    out = asyncio.run(hook(_todo(text), "t1", None))
    reason = out["hookSpecificOutput"]["permissionDecisionReason"]
    assert out["hookSpecificOutput"]["permissionDecision"] == "deny"
    assert reason.startswith("F504 CONSTRAINT_VIOLATED:")
    # The refusal and the record it leaves hold no secret either.
    assert text not in reason or text.startswith("-----BEGIN")
    assert "AKIAABCDEFGHIJKLMNOP" not in json.dumps(list(adapter.call_records))


@pytest.mark.parametrize(
    ("name", "secret"),
    [
        ("ghp_aBcDeFgHiJkLmNoPqRsTuVwXyZ0123456789", "ghp_aBc"),
        ("mcp__srv__hk_live_9f8e7d6c5b4a39281706", "hk_live"),
        # Unregistered tokens glued after `_` (#148): a token starts after
        # any character that is not an ASCII letter or digit.
        ("mcp__srv__ghp_aBcDeFgHiJkLmNoPqRsTuVwXyZ0123456789", "ghp_aBc"),
        ("mcp__srv__AKIAQ7ZX2M4K9T3B8N5W", "AKIAQ7ZX"),
        ("mcp__AKIAQ7ZX2M4K9T3B8N5W__list", "AKIAQ7ZX"),
        ("mcp__srv__sk-proja1B2a1B2a1B2a1B2a1B2a1B2", "sk-proj"),
        ("mcp__srv__eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxIn0.abc_DEF-123", "eyJhbG"),
    ],
)
def test_layer_redacts_a_tool_name_that_holds_a_secret(
    tmp_path: Path, name: str, secret: str
) -> None:
    """The name of a call is the model's (or an MCP server's): its call
    record, the audit record exported from it and the diagnostic hold the
    redacted name, as the binding's trace does (§6.7; security round 4,
    batch 5)."""
    import asyncio

    adapter = _adapter(tmp_path, secret_values=("hk_live_9f8e7d6c5b4a39281706",))
    hook = adapter._make_pretooluse_safety_hook()
    out = asyncio.run(hook({"tool_name": name, "tool_input": {}}, "t1", None))
    reason = out["hookSpecificOutput"]["permissionDecisionReason"]
    assert out["hookSpecificOutput"]["permissionDecision"] == "deny"
    kept = (
        reason
        + json.dumps(list(adapter.call_records))
        + json.dumps([[d.message, d.location] for d in adapter.diagnostics])
        + json.dumps(adapter.export_action_records("s"))
    )
    assert secret not in kept
    (record,) = adapter.export_action_records("s")
    assert "[REDACTED]" in record["tool"]
    assert record["intent"] == f"{record['tool']} call"


@pytest.mark.parametrize(
    ("name", "shown"),
    [
        ("ghp_aBcDeFgHiJkLmNoPqRsTuVwXyZ0123456789", "[REDACTED]"),
        ("mcp__srv__hk_live_9f8e7d6c5b4a39281706", "mcp__srv__[REDACTED]"),
    ],
)
def test_layer_asks_with_no_secret_in_its_reason(
    tmp_path: Path, name: str, shown: str
) -> None:
    """The reason of an ask (F502), the diagnostic a host's permission flow
    shows and passes on, named the tool verbatim, though the call record
    redacted it (§6.7; security round 5, batch 5, the sibling of the
    binding's unredacted refusals)."""
    import asyncio

    adapter = _adapter(tmp_path, secret_values=("hk_live_9f8e7d6c5b4a39281706",))
    record = {"tool": name, "ontology": "2.2.0", "capability": "execute"}
    assert adapter.mapper.load_bindings([record]) == []
    hook = adapter._make_pretooluse_safety_hook()
    out = asyncio.run(
        hook(
            {"tool_name": name, "tool_input": {}, "permission_mode": "default"},
            "t1",
            None,
        )
    )
    reason = out["hookSpecificOutput"]["permissionDecisionReason"]
    assert out["hookSpecificOutput"]["permissionDecision"] == "ask"
    assert reason.startswith(f"F502 APPROVAL_REQUIRED: {shown} (capability 'execute')")
    kept = reason + json.dumps(list(adapter.call_records))
    assert "ghp_aBc" not in kept and "hk_live" not in kept


@pytest.mark.parametrize("text", ALLOWED)
def test_layer_lets_persist_prose_pass(tmp_path: Path, text: str) -> None:
    import asyncio

    adapter = _adapter(tmp_path)
    hook = adapter._make_pretooluse_safety_hook()
    out = asyncio.run(hook(_todo(text), "t1", None))
    assert out.get("hookSpecificOutput", {}).get("permissionDecision") != "deny"


def test_layer_registers_the_hosts_secrets(tmp_path: Path) -> None:
    import asyncio

    adapter = _adapter(tmp_path, secret_values=("s3cr3t-value",))
    hook = adapter._make_pretooluse_safety_hook()
    out = asyncio.run(hook(_todo("deploy with s3cr3t-value"), "t1", None))
    assert out["hookSpecificOutput"]["permissionDecision"] == "deny"
    # The store the adapter made redacts with the same values, and no
    # secret enters recorded_by.
    assert adapter.evidence_store.redactor is adapter.redactor
    assert "s3cr3t-value" not in json.dumps(adapter.recorded_by)


def test_include_takes_another_redactors_values_and_patterns() -> None:
    """A store that writes records for a runner takes what the runner's
    redactor recognises (§6.7): its registered values, in every form, and
    its own patterns; the other redactor is not changed."""
    from grounded_agency.state.redaction import DEFAULT_REDACTOR, Redactor

    marker = re.compile(r"sig=(?P<secret>[A-Za-z0-9]{16,})")
    runner = Redactor(["reg-9f8e7d6c5b4a3210"], patterns=[marker])
    store = Redactor()
    store.include(runner)
    store.include(runner)
    store.include(store)
    assert store.redact_text("k=reg-9f8e7d6c5b4a3210")[0] == "k=[REDACTED]"
    # A form the value travels in (JSON-escaped), as the runner registered it.
    assert store.redact_text(json.dumps({"k": "reg-9f8e7d6c5b4a3210"}))[1]
    assert store.redact_text("u?sig=AbCdEf0123456789XyZ")[0] == "u?sig=[REDACTED]"
    # The store keeps its own (default) patterns.
    assert store.redact_text("password=hunter2hunter2")[1]
    # Nothing flows back, and the shared default learns nothing.
    assert runner.redact_text("password=hunter2hunter2")[1] is False
    assert DEFAULT_REDACTOR.redact_text("reg-9f8e7d6c5b4a3210")[1] is False


# A value holding a lone surrogate (a code point no UTF-16 pair holds) is read
# whole (security round 9 #9). Python reads one as a code point; the
# TypeScript redactor read it as no character and stopped at it. These cases
# are not in redact.json: a JSON loader that turns the file into a module
# (Vite's) refuses a lone surrogate's escape. packages/acs-core/test/
# redact.test.ts holds the same cases.
LONE_SURROGATES = [
    ('{"password": "Zq8\ud800xW3vK9pL2"}', '{"password": "[REDACTED]"}'),
    ('"password": "correct horse\ud800 battery staple"', '"password": "[REDACTED]"'),
    ("curl -u alice:Zq8\ud800xW3vK9pL2", "curl -u alice:[REDACTED]"),
    ("Cookie: sid=Zq8x\ud800W3vK9pL2", "Cookie: [REDACTED]"),
    ("Authorization: Bearer Zq8\udc00xW3vK9pL2", "Authorization: Bearer [REDACTED]"),
    (
        "machine h login a password Zq8\udc00xW3vK9pL2",
        "machine h login a password [REDACTED]",
    ),
    ("--api-key Zq8\udc00xW3vK9pL2", "--api-key [REDACTED]"),
]


@pytest.mark.parametrize(("text", "expected"), LONE_SURROGATES)
def test_a_value_holding_a_lone_surrogate_is_redacted_whole(
    text: str, expected: str
) -> None:
    assert redact_text(text) == (expected, True)
    assert DEFAULT_REDACTOR.redact({"text": text})[0] == {"text": expected}


def test_the_lone_surrogate_cases_are_the_typescript_tests() -> None:
    """Both redactors are held to the same cases."""
    root = Path(__file__).resolve().parents[1]
    ts = (root / "packages" / "acs-core" / "test" / "redact.test.ts").read_text(
        encoding="utf-8"
    )
    block = ts[
        ts.index("const LONE_SURROGATES") : ts.index(
            "];", ts.index("const LONE_SURROGATES")
        )
    ]
    pairs = re.findall(r"\['((?:[^'\\]|\\.)*)', '((?:[^'\\]|\\.)*)'\]", block)
    decoded = [
        tuple(json.loads('"' + s.replace('"', '\\"') + '"') for s in pair)
        for pair in pairs
    ]
    assert decoded == LONE_SURROGATES
