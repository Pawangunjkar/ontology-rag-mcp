"""Unit tests for intent classification."""

from ontology_core.intent import QueryIntent, classify_intent


def test_flow_intent():
    assert classify_intent("walk me through what happens when a user places an order") == QueryIntent.FLOW
    assert classify_intent("how does the payment flow work") == QueryIntent.FLOW


def test_endpoint_intent():
    assert classify_intent("What REST endpoints does this expose?") == QueryIntent.ENDPOINT
    assert classify_intent("list all routes") == QueryIntent.ENDPOINT


def test_class_intent():
    assert classify_intent("Explain the OrderService class") == QueryIntent.CLASS


def test_config_intent():
    assert classify_intent("show application.yml configuration") == QueryIntent.CONFIG


def test_default_intent():
    assert classify_intent("database connection pool") == QueryIntent.DEFAULT
