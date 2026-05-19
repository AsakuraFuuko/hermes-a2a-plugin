"""Tests for server-side protocol compatibility helpers."""

from pathlib import Path
import json
import sys

sys.path.insert(0, str(Path(__file__).parent.parent.parent))

from a2a.core.protocol_compat import annotate_audit_metadata, rewrite_jsonrpc_method_aliases


def test_rewrite_jsonrpc_method_aliases_keeps_legacy_method():
    raw, original, rewritten = rewrite_jsonrpc_method_aliases(
        b'{"jsonrpc":"2.0","id":"1","method":"message/send","params":{}}'
    )

    assert raw == b'{"jsonrpc":"2.0","id":"1","method":"message/send","params":{}}'
    assert original == "message/send"
    assert rewritten == "message/send"


def test_rewrite_jsonrpc_method_aliases_rewrites_pascal_case():
    raw, original, rewritten = rewrite_jsonrpc_method_aliases(
        b'{"jsonrpc":"2.0","id":"1","method":"GetTask","params":{"id":"task-1"}}'
    )

    assert original == "GetTask"
    assert rewritten == "tasks/get"
    assert b'"method":"tasks/get"' in raw


def test_rewrite_jsonrpc_method_aliases_produces_parseable_json():
    raw, _, _ = rewrite_jsonrpc_method_aliases(
        b'{"jsonrpc":"2.0","id":"1","method":"SendMessage","params":{"message":{}}}'
    )

    payload = json.loads(raw.decode("utf-8"))
    assert payload["method"] == "message/send"


def test_annotate_audit_metadata_marks_alias_mapping():
    metadata = annotate_audit_metadata({"method": "SendMessage"})

    assert metadata["protocol_method_alias"] == "message/send"
