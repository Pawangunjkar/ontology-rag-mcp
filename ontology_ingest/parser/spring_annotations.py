"""Spring annotation helpers for endpoint and stereotype extraction."""

from __future__ import annotations

HTTP_METHOD_ANNOTATIONS = {
    "GetMapping": "GET",
    "PostMapping": "POST",
    "PutMapping": "PUT",
    "DeleteMapping": "DELETE",
    "PatchMapping": "PATCH",
    "RequestMapping": "REQUEST",
}

SPRING_STEREOTYPES = {
    "RestController": "controller",
    "Controller": "controller",
    "Service": "service",
    "Repository": "repository",
    "FeignClient": "feign",
}


def _annotation_simple_name(ann) -> str:
    return ann.name.split(".")[-1] if hasattr(ann, "name") else str(ann)


def parse_annotation_value(ann, key: str = "value") -> str:
    if not hasattr(ann, "element") or ann.element is None:
        return ""
    el = ann.element
    if hasattr(el, "value"):
        return str(el.value).strip('"')
    if hasattr(el, "__iter__"):
        for pair in el:
            if hasattr(pair, "name") and pair.name == key:
                return str(pair.value).strip('"')
    return ""


def extract_request_mapping_prefix(annotations: list) -> str:
    for ann in annotations:
        name = _annotation_simple_name(ann)
        if name in ("RequestMapping", "RestController"):
            val = parse_annotation_value(ann) or parse_annotation_value(ann, "path")
            if val:
                return val if val.startswith("/") else f"/{val}"
    return ""


def extract_http_mapping(method_annotations: list, class_prefix: str = "") -> tuple[str, str]:
    http_method = ""
    route = ""

    for ann in method_annotations:
        name = _annotation_simple_name(ann)
        if name in HTTP_METHOD_ANNOTATIONS:
            http_method = HTTP_METHOD_ANNOTATIONS[name]
            if name == "RequestMapping":
                method_val = parse_annotation_value(ann, "method")
                if method_val:
                    http_method = method_val.replace("RequestMethod.", "").upper()
            route = parse_annotation_value(ann) or parse_annotation_value(ann, "path")
            break

    if route and not route.startswith("/"):
        route = f"/{route}"

    full_route = class_prefix.rstrip("/") + (route or "")
    if not full_route:
        full_route = class_prefix or "/"
    if not full_route.startswith("/"):
        full_route = f"/{full_route}"

    return http_method, full_route


def is_controller(annotations: list[str]) -> bool:
    return any(a in ("RestController", "Controller") for a in annotations)


def is_service(annotations: list[str]) -> bool:
    return "Service" in annotations


def is_repository(annotations: list[str]) -> bool:
    return "Repository" in annotations


def is_feign_client(annotations: list[str]) -> bool:
    return "FeignClient" in annotations
