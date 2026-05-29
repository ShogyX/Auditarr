"""Canonical rule-signature behaviour used to suppress redundant
suggestions (built-in engines + AI). Two rules are redundant iff they
match the same condition and apply the same actions, regardless of
ordering."""

from __future__ import annotations

from app.rules.redundancy import rule_signature


def test_condition_order_does_not_change_signature() -> None:
    a = {
        "match": {
            "all": [
                {"field": "video_codec", "op": "eq", "value": "hevc"},
                {"field": "bitrate_kbps", "op": "gt", "value": 25000},
            ]
        },
        "actions": [{"type": "set_severity", "severity": "warn"}],
    }
    b = {
        "match": {
            "all": [
                {"field": "bitrate_kbps", "op": "gt", "value": 25000},
                {"field": "video_codec", "op": "eq", "value": "hevc"},
            ]
        },
        "actions": [{"type": "set_severity", "severity": "warn"}],
    }
    assert rule_signature(a) == rule_signature(b)


def test_value_list_order_does_not_change_signature() -> None:
    a = {
        "match": {"field": "video_codec", "op": "in", "value": ["hevc", "x265"]},
        "actions": [{"type": "add_tag", "tag": "x"}],
    }
    b = {
        "match": {"field": "video_codec", "op": "in", "value": ["x265", "hevc"]},
        "actions": [{"type": "add_tag", "tag": "x"}],
    }
    assert rule_signature(a) == rule_signature(b)


def test_action_order_does_not_change_signature() -> None:
    a = {
        "match": {"field": "container", "op": "eq", "value": "avi"},
        "actions": [
            {"type": "set_severity", "severity": "warn"},
            {"type": "add_tag", "tag": "legacy"},
        ],
    }
    b = {
        "match": {"field": "container", "op": "eq", "value": "avi"},
        "actions": [
            {"type": "add_tag", "tag": "legacy"},
            {"type": "set_severity", "severity": "warn"},
        ],
    }
    assert rule_signature(a) == rule_signature(b)


def test_different_action_param_changes_signature() -> None:
    base = {"match": {"field": "container", "op": "eq", "value": "avi"}}
    a = {**base, "actions": [{"type": "add_tag", "tag": "legacy"}]}
    b = {**base, "actions": [{"type": "add_tag", "tag": "old"}]}
    assert rule_signature(a) != rule_signature(b)


def test_different_match_changes_signature() -> None:
    a = {
        "match": {"field": "video_codec", "op": "eq", "value": "hevc"},
        "actions": [{"type": "add_tag", "tag": "x"}],
    }
    b = {
        "match": {"field": "video_codec", "op": "eq", "value": "h264"},
        "actions": [{"type": "add_tag", "tag": "x"}],
    }
    assert rule_signature(a) != rule_signature(b)


def test_malformed_definitions_return_none() -> None:
    assert rule_signature(None) is None
    assert rule_signature({}) is None
    assert rule_signature({"match": {"field": "x", "op": "eq", "value": 1}}) is None
    assert rule_signature({"actions": [{"type": "add_tag", "tag": "x"}]}) is None
