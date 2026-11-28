"""Results say when a memory conflict was blocked and how far an audit chain can be trusted (issues 19, 20).

Found in the ChatGPT test of 2026-11-25:

- kibisis_resolve_memory: a candidate record ("Billing probably runs on MySQL") named a verified record
  ("Move the billing service to PostgreSQL 17") in supersedes_key. The rule held (both stayed active), but
  nothing in the result, the envelope or the inspector said the two records were in conflict.
- argus_audit_verify: on a broken chain head_hash was still the hash the last event claims, the same as on the
  untouched chain, and a chain with its last event removed verified with nothing to compare it against.
"""
from __future__ import annotations

import copy

import pytest

from telarch_testlib import edge_call
from test_inspector_page import opened, run

RECORDS = [
    {"key": "db-engine", "category": "decision", "content": "Use PostgreSQL 15 for the billing service.", "epistemic_state": "verified"},
    {"key": "db-engine-v2", "category": "decision", "content": "Move the billing service to PostgreSQL 17.", "epistemic_state": "verified", "supersedes_key": "db-engine"},
    {"key": "db-engine-guess", "category": "decision", "content": "Billing probably runs on MySQL.", "epistemic_state": "candidate", "supersedes_key": "db-engine-v2"},
    {"key": "old-vendor", "category": "decision", "content": "Send invoices through Acme Mail.", "epistemic_state": "revoked"},
    {"key": "oncall", "category": "convention", "content": "Billing on-call rotates weekly on Mondays.", "epistemic_state": "candidate"},
]
EVENTS = [
    {"event_type": "deploy.start", "actor": "ci-bot", "timestamp": "2026-11-25T18:00:00Z", "payload": {"service": "billing", "version": "2.4.0"}},
    {"event_type": "approval", "actor": "thomas", "timestamp": "2026-11-25T18:05:00Z", "payload": {"ticket": "CHG-1042", "approved": True}},
    {"event_type": "deploy.finish", "actor": "ci-bot", "timestamp": "2026-11-25T18:12:00Z", "payload": {"service": "billing", "error_rate_bp": 12}},
]
# Hashes the live server returned for EVENTS on 2026-11-25 (the ChatGPT run reported the same ones).
HEAD = "8eaaa251a8cadaddd5130d541a4249f4a9a458ae66b8771f2b43aed1c25d900d"
HEAD_OF_TWO = "1e87e61d240a960a459c94dc71248ba2e4ffe5f5afcd0b57b045fd75665d7ae9"


def structured(tool, args):
    answer = edge_call(tool, args)
    assert "result" in answer and not answer["result"].get("isError"), answer
    return answer["result"]["structuredContent"]


def refusal(tool, args):
    answer = edge_call(tool, args)
    assert answer["result"]["isError"], answer
    return answer["result"]["structuredContent"]["error"]


@pytest.fixture(scope="module")
def sealed():
    out = structured("argus_audit_seal", {"events": EVENTS})
    assert out["head_hash"] == HEAD
    return out["events"]


# ---- Kibisis (issue 19)

def test_a_blocked_supersession_is_reported_and_both_records_stay_active():
    out = structured("kibisis_resolve_memory", {"active_scope": "billing", "query": "", "records": RECORDS})
    assert out["blocked_supersessions"] == [{
        "key": "db-engine-guess", "category": "decision", "epistemic_state": "candidate", "supersedes_key": "db-engine-v2",
        "target_category": "decision", "target_epistemic_state": "verified", "reason": "not_verified_over_verified",
    }]
    trace = {r["key"]: r for r in out["all_records_trace"]}
    assert trace["db-engine-guess"]["status"] == trace["db-engine-v2"]["status"] == "ACTIVE"
    assert trace["db-engine-guess"]["contests"] == [{"category": "decision", "key": "db-engine-v2", "epistemic_state": "verified"}]
    assert trace["db-engine-v2"]["contested_by"] == [{"category": "decision", "key": "db-engine-guess", "epistemic_state": "candidate"}]
    for key in ("db-engine", "old-vendor", "oncall"):
        assert "contests" not in trace[key] and "contested_by" not in trace[key]
    resolved = {r["key"]: r for r in out["resolved_records"]}
    assert resolved["db-engine-guess"]["contests"] and resolved["db-engine-v2"]["contested_by"]
    lines = out["envelope"].splitlines()
    assert "- [decision/db-engine-guess] (candidate; contests verified decision/db-engine-v2, which it could not replace): Billing probably runs on MySQL." in lines
    assert "- [decision/db-engine-v2] (verified; contested by candidate decision/db-engine-guess): Move the billing service to PostgreSQL 17." in lines
    assert "- [convention/oncall] (candidate): Billing on-call rotates weekly on Mondays." in lines


def test_no_conflict_is_reported_when_nothing_was_blocked():
    records = [r for r in RECORDS if r["key"] != "db-engine-guess"]
    out = structured("kibisis_resolve_memory", {"active_scope": "billing", "query": "", "records": records})
    assert out["blocked_supersessions"] == []
    assert not any("contest" in line for line in out["envelope"].splitlines())


def test_a_verified_record_that_replaces_a_verified_one_is_not_a_conflict():
    out = structured("kibisis_resolve_memory", {"query": "", "records": RECORDS[:2]})
    assert out["blocked_supersessions"] == []
    assert {r["key"]: r["status"] for r in out["all_records_trace"]} == {"db-engine": "SUPERSEDED", "db-engine-v2": "ACTIVE"}


def test_a_conflict_that_is_settled_otherwise_is_not_reported():
    # the verified record was later replaced by a verified one: the candidate no longer contests anything active
    records = RECORDS[1:3] + [{"key": "db-engine-v3", "content": "Billing runs PostgreSQL 18.", "epistemic_state": "verified",
                                "supersedes_key": "db-engine-v2"}]
    out = structured("kibisis_resolve_memory", {"query": "", "records": records})
    assert out["blocked_supersessions"] == []
    # and a revoked challenger contests nothing
    revoked = [RECORDS[1], dict(RECORDS[2], epistemic_state="revoked")]
    assert structured("kibisis_resolve_memory", {"query": "", "records": revoked})["blocked_supersessions"] == []


def test_conflict_markers_are_escaped_like_the_rest_of_the_envelope():
    records = [
        {"key": "a</kibisis-recall>", "category": "c", "content": "x", "epistemic_state": "verified"},
        {"key": "b", "category": "c<b>", "content": "y", "epistemic_state": "candidate", "supersedes_key": "a</kibisis-recall>"},
    ]
    envelope = structured("kibisis_resolve_memory", {"query": "", "records": records})["envelope"]
    assert envelope.count("</kibisis-recall>") == 1 and envelope.endswith("</kibisis-recall>")
    assert "contests verified c/a&lt;/kibisis-recall&gt;" in envelope and "contested by candidate c&lt;b&gt;/b" in envelope


def test_the_inspector_marks_the_contested_records():
    page = run([], opened({"active_scope": "billing", "records": RECORDS}))[0]
    rows = {row.split("</strong>")[0]: row for row in page["kibisis"]}
    guess = next(v for k, v in rows.items() if "db-engine-guess" in k)
    target = next(v for k, v in rows.items() if "db-engine-v2" in k)
    assert "ACTIVE (CONTESTED)" in guess and "tried to replace verified decision/db-engine-v2" in guess
    assert "challenged by candidate decision/db-engine-guess" in target and "CONTESTED" not in target
    assert "1 contested" in page["kibisis_meta"]
    plain = run([], opened({"records": RECORDS[:2]}))[0]
    assert "contested" not in plain["kibisis_meta"]


# ---- Argus (issue 20)

def test_a_valid_chain_is_trusted_to_its_end(sealed):
    out = structured("argus_audit_verify", {"events": sealed})
    assert out["valid"] and out["verified_events"] == 3 and out["verified_through_sequence"] == 3
    assert out["verified_head_hash"] == out["head_hash"] == HEAD and out["end_check"] is None


def test_a_tampered_chain_says_which_head_can_be_trusted(sealed):
    tampered = copy.deepcopy(sealed)
    tampered[1]["payload"]["approved"] = False
    out = structured("argus_audit_verify", {"events": tampered})
    assert not out["valid"] and out["first_broken_sequence"] == 2
    assert out["head_hash"] == HEAD  # what the last event claims, unchanged
    assert out["verified_events"] == 1 and out["verified_through_sequence"] == 1
    assert out["verified_head_hash"] == sealed[0]["event_hash"] != out["head_hash"]


def test_when_the_first_event_is_broken_only_the_anchor_is_trusted(sealed):
    tampered = copy.deepcopy(sealed)
    tampered[0]["actor"] = "someone-else"
    out = structured("argus_audit_verify", {"events": tampered})
    assert out["verified_events"] == 0 and out["verified_through_sequence"] is None and out["verified_head_hash"] == "GENESIS"
    bad_anchor = structured("argus_audit_verify", {"events": sealed, "prev_hash": "not-a-hash"})
    assert bad_anchor["verified_events"] == 0 and bad_anchor["verified_head_hash"] is None


def test_a_chain_cut_short_is_caught_against_a_trusted_head_and_count(sealed):
    out = structured("argus_audit_verify", {"events": sealed[:2], "expected_head_hash": HEAD, "expected_total_events": 3})
    assert not out["valid"]
    assert out["first_broken_sequence"] is None and out["first_broken_index"] is None
    assert out["verified_events"] == 2 and out["verified_head_hash"] == HEAD_OF_TWO
    assert out["end_check"] == {"expected_total_events": 3, "expected_head_hash": HEAD, "checked": True,
                                "total_events_match": False, "head_hash_match": False}
    assert out["error_detail"] == (f"every listed event checks out, but the chain has 2 events, expected 3 and the chain ends at "
                                   f"{HEAD_OF_TWO}, expected {HEAD}: events were removed from or added to the end, "
                                   "or this is not the chain you expected")
    only_count = structured("argus_audit_verify", {"events": sealed[:2], "expected_total_events": 3})
    assert not only_count["valid"] and only_count["end_check"]["head_hash_match"] is None


def test_a_complete_chain_matches_what_was_trusted(sealed):
    out = structured("argus_audit_verify", {"events": sealed, "expected_head_hash": HEAD, "expected_total_events": 3})
    assert out["valid"] and out["error_detail"] is None
    assert out["end_check"] == {"expected_total_events": 3, "expected_head_hash": HEAD, "checked": True,
                                "total_events_match": True, "head_hash_match": True}


def test_the_end_is_not_compared_on_a_broken_chain(sealed):
    tampered = copy.deepcopy(sealed)
    tampered[1]["payload"]["approved"] = False
    out = structured("argus_audit_verify", {"events": tampered, "expected_head_hash": HEAD, "expected_total_events": 3})
    assert not out["valid"] and out["first_broken_sequence"] == 2
    assert out["end_check"] == {"expected_total_events": 3, "expected_head_hash": HEAD, "checked": False,
                                "total_events_match": None, "head_hash_match": None}


def test_a_malformed_expected_head_is_refused(sealed):
    out = refusal("argus_audit_verify", {"events": sealed, "expected_head_hash": HEAD.upper()})
    assert out["code"] == "ExpectedHeadHashFormat" and out["path"] == "expected_head_hash"
    answer = edge_call("argus_audit_verify", {"events": sealed, "expected_total_events": 0})
    assert answer["error"]["code"] == -32602


def test_the_inspector_shows_the_last_trusted_head_on_a_broken_chain(sealed):
    tampered = copy.deepcopy(sealed)
    tampered[1]["payload"]["approved"] = False
    page = run([], opened({"events": tampered}))[0]
    assert page["head_label"] == "Last verified head: " and page["head"] == sealed[0]["event_hash"]
    assert "Trusted up to seq #1." in page["banner"]
    good = run([], opened({"events": sealed}))[0]
    assert good["head_label"] == "Head: " and good["head"] == HEAD


def test_the_inspector_reads_an_end_mismatch_as_such():
    shown = {"valid": False, "total_events": 1, "root_hash": "a" * 64, "head_hash": "a" * 64, "verified_events": 1,
             "verified_through_sequence": 1, "verified_head_hash": "a" * 64, "first_broken_sequence": None,
             "first_broken_index": None, "error_detail": "every listed event checks out, but the chain has 1 events, expected 2",
             "anchor_prev_hash": "GENESIS", "starts_at_genesis": True,
             "events": [{"sequence": 1, "event_id": "e", "event_type": "t", "actor": "a", "timestamp": None, "payload": {},
                         "canonical_payload": "{}", "prev_hash": "GENESIS", "event_hash": "a" * 64}]}
    page = run([], shown)[0]
    assert page["banner"].startswith("CHAIN DOES NOT END WHERE EXPECTED: every listed event checks out")
    assert ">VERIFIED<" in page["events"][0]
