"""Unit tests for Spring annotation extraction."""

import pytest

from ontology_ingest.parser.spring_annotations import (
    extract_http_mapping,
    extract_request_mapping_prefix,
    is_controller,
    is_service,
)


class FakeAnnotation:
    def __init__(self, name, element=None):
        self.name = name
        self.element = element


class FakeElement:
    def __init__(self, value):
        self.value = value


def test_is_controller():
    assert is_controller(["RestController"])
    assert not is_controller(["Service"])


def test_is_service():
    assert is_service(["Service"])
    assert not is_service(["Controller"])


def test_extract_request_mapping_prefix():
    anns = [FakeAnnotation("RequestMapping", FakeElement('"/api"'))]
    assert extract_request_mapping_prefix(anns) == "/api"


def test_extract_http_mapping_get():
    anns = [FakeAnnotation("GetMapping", FakeElement('"/owners"'))]
    method, route = extract_http_mapping(anns, "/api")
    assert method == "GET"
    assert route == "/api/owners"


def test_extract_http_mapping_post():
    anns = [FakeAnnotation("PostMapping", FakeElement('"/pets"'))]
    method, route = extract_http_mapping(anns, "")
    assert method == "POST"
    assert route == "/pets"
