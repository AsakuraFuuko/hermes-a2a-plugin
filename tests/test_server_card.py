"""Tests for server-side Agent Card spec generation."""

from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).parent.parent.parent))

from a2a.core.server_card import build_agent_card_spec


def test_build_agent_card_spec_defaults(monkeypatch):
    monkeypatch.delenv("HERMES_A2A_AGENT_NAME", raising=False)
    monkeypatch.delenv("HERMES_A2A_AGENT_SKILLS", raising=False)
    monkeypatch.delenv("HERMES_A2A_PROTOCOL_VERSION", raising=False)

    card = build_agent_card_spec(18802, "127.0.0.1")

    assert card["name"] == "Hermes"
    assert card["protocolVersion"] == "1.0.0"
    assert card["url"] == "http://127.0.0.1:18802/a2a/jsonrpc"
    assert card["preferredTransport"] == "JSONRPC"
    assert card["supportsAuthenticatedExtendedCard"] is True
    assert card["supportedInterfaces"][0]["protocolVersion"] == "1.0.0"
    assert card["supportedInterfaces"][1]["protocolVersion"] == "0.3.0"
    assert len(card["supportedInterfaces"]) == 2
    assert card["additionalInterfaces"][0]["transport"] == "JSONRPC"
    assert card["additionalInterfaces"][0]["protocolVersion"] == "0.3.0"
    assert card["supportedInterfaces"][0]["url"] == card["url"]
    assert card["capabilities"]["streaming"] is True
    assert len(card["skills"]) >= 5


def test_build_agent_card_spec_honors_env_overrides(monkeypatch):
    monkeypatch.setenv("HERMES_A2A_AGENT_NAME", "Hermes Rewritten")
    monkeypatch.setenv("HERMES_A2A_AGENT_SKILLS", "coding,terminal")
    monkeypatch.setenv("HERMES_A2A_PROTOCOL_VERSION", "0.3.0")

    card = build_agent_card_spec(18802, "localhost")

    assert card["name"] == "Hermes Rewritten"
    assert card["protocolVersion"] == "0.3.0"
    assert [skill["id"] for skill in card["skills"]] == ["coding", "terminal"]
    assert card["supportedInterfaces"][0]["protocolVersion"] == "0.3.0"
    assert len(card["supportedInterfaces"]) == 1
