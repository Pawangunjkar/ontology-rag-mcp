"""Offline regex intent classifier — routes queries to retrieval profiles."""

from __future__ import annotations

import re
from enum import Enum


class QueryIntent(str, Enum):
    FLOW = "flow"
    ENDPOINT = "endpoint"
    CLASS = "class"
    CONFIG = "config"
    DEFAULT = "default"


FLOW_PATTERNS = [
    r"\bwalk\s+(me\s+)?through\b",
    r"\bwhat\s+happens\b",
    r"\bflow\b",
    r"\bsequence\b",
    r"\bwhen\s+a\s+user\b",
    r"\brequest\s+flow\b",
    r"\bhow\s+does\s+.+\s+work\b",
]

ENDPOINT_PATTERNS = [
    r"\bendpoints?\b",
    r"\brest\s+api\b",
    r"\broutes?\b",
    r"\bhttp\s+methods?\b",
    r"\b@(get|post|put|delete|patch)mapping\b",
    r"\bapi\s+expose",
]

CLASS_PATTERNS = [
    r"\bclass\b",
    r"\bservice\b",
    r"\brepository\b",
    r"\bexplain\b.+\b(class|service)\b",
    r"\bwhat\s+does\b.+\bdo\b",
]

CONFIG_PATTERNS = [
    r"\bconfig(uration)?\b",
    r"\bapplication\.(yml|properties|yaml)\b",
    r"\bproperties\b",
    r"\byml\b",
    r"\benvironment\b",
]

INTENT_BOOSTS = {
    QueryIntent.FLOW: "flowName^5 route^3 summary^2 text",
    QueryIntent.ENDPOINT: "route^5 httpMethod^4 className^3 summary^2",
    QueryIntent.CLASS: "className^5 fullyQualifiedName^4 summary^2 text",
    QueryIntent.CONFIG: "chunkType:config^5 text^2 summary^2",
    QueryIntent.DEFAULT: "className^3 summary^2 text route^2 fullyQualifiedName^2",
}


def classify_intent(query: str) -> QueryIntent:
    q = query.lower()
    for pattern in FLOW_PATTERNS:
        if re.search(pattern, q):
            return QueryIntent.FLOW
    for pattern in ENDPOINT_PATTERNS:
        if re.search(pattern, q):
            return QueryIntent.ENDPOINT
    for pattern in CLASS_PATTERNS:
        if re.search(pattern, q):
            return QueryIntent.CLASS
    for pattern in CONFIG_PATTERNS:
        if re.search(pattern, q):
            return QueryIntent.CONFIG
    return QueryIntent.DEFAULT


def boost_fields_for_intent(intent: QueryIntent) -> str:
    return INTENT_BOOSTS.get(intent, INTENT_BOOSTS[QueryIntent.DEFAULT])
