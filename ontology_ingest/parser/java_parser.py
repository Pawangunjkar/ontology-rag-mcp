"""Java/Spring Boot parser using javalang (pure Python, no native deps)."""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import javalang

from ontology_ingest.parser.spring_annotations import (
    HTTP_METHOD_ANNOTATIONS,
    SPRING_STEREOTYPES,
    extract_http_mapping,
    extract_request_mapping_prefix,
    is_controller,
    is_feign_client,
    is_repository,
    is_service,
    parse_annotation_value,
)

logger = logging.getLogger(__name__)


@dataclass
class MethodInfo:
    name: str
    signature: str
    annotations: list[str] = field(default_factory=list)
    return_type: str = ""
    parameters: list[str] = field(default_factory=list)
    start_line: int = 0
    end_line: int = 0
    summary: str = ""
    calls: list[str] = field(default_factory=list)
    http_method: str = ""
    route: str = ""


@dataclass
class ClassInfo:
    package: str
    name: str
    fqn: str
    file_path: str
    annotations: list[str] = field(default_factory=list)
    extends: str = ""
    implements: list[str] = field(default_factory=list)
    imports: list[str] = field(default_factory=list)
    dependencies: list[str] = field(default_factory=list)
    methods: list[MethodInfo] = field(default_factory=list)
    fields: list[str] = field(default_factory=list)
    start_line: int = 0
    end_line: int = 0
    is_controller: bool = False
    is_service: bool = False
    is_repository: bool = False
    is_feign_client: bool = False
    feign_target: str = ""
    class_route_prefix: str = ""


def _annotation_name(ann) -> str:
    if hasattr(ann, "name"):
        return ann.name.split(".")[-1]
    return str(ann)


def _type_name(t) -> str:
    if t is None:
        return "void"
    if hasattr(t, "name"):
        parts = [t.name]
        if hasattr(t, "arguments") and t.arguments:
            args = ", ".join(_type_name(a.type) if hasattr(a, "type") else str(a) for a in t.arguments)
            parts.append(f"<{args}>")
        if hasattr(t, "dimensions") and t.dimensions:
            parts.append("[]" * len(t.dimensions))
        return "".join(parts)
    return str(t)


def _extract_dependencies(tree, class_decl) -> list[str]:
    deps: list[str] = []
    # Field injection
    for _, field_decl in class_decl.filter(javalang.tree.FieldDeclaration):
        for declarator in field_decl.declarators:
            for ann in field_decl.annotations or []:
                if _annotation_name(ann) in ("Autowired", "Inject", "Resource"):
                    deps.append(declarator.name)
    # Constructor injection
    for ctor in class_decl.constructors or []:
        for param in ctor.parameters:
            deps.append(param.name)
    return deps


def _heuristic_summary(method_name: str, return_type: str, annotations: list[str]) -> str:
    ann_str = ", ".join(annotations[:3])
    return f"Method {method_name} returning {return_type}" + (f" [{ann_str}]" if ann_str else "")


def _extract_method_calls(method_node, class_fields: set[str]) -> list[str]:
    """Heuristic: find MethodInvocation on field names (injected deps)."""
    calls: list[str] = []
    try:
        for _, inv in method_node.filter(javalang.tree.MethodInvocation):
            if inv.qualifier and inv.qualifier in class_fields:
                calls.append(f"{inv.qualifier}.{inv.member}")
            elif inv.member:
                calls.append(inv.member)
    except Exception:
        pass
    return calls


def parse_java_file(file_path: Path, module: str = "") -> ClassInfo | None:
    try:
        source = file_path.read_text(encoding="utf-8", errors="replace")
        tree = javalang.parse.parse(source)
    except (javalang.parser.JavaSyntaxError, Exception) as exc:
        logger.debug("Parse skip %s: %s", file_path, exc)
        return None

    package = tree.package.name if tree.package else ""
    imports = [imp.path for imp in (tree.imports or [])]

    for type_decl in tree.types:
        if not isinstance(type_decl, javalang.tree.ClassDeclaration):
            continue

        class_name = type_decl.name
        fqn = f"{package}.{class_name}" if package else class_name
        annotations = [_annotation_name(a) for a in (type_decl.annotations or [])]

        methods: list[MethodInfo] = []
        fields = [d.name for _, fd in type_decl.filter(javalang.tree.FieldDeclaration) for d in fd.declarators]
        field_set = set(fields)
        deps = _extract_dependencies(tree, type_decl)

        class_route_prefix = extract_request_mapping_prefix(type_decl.annotations or [])

        for method in type_decl.methods or []:
            method_anns = [_annotation_name(a) for a in (method.annotations or [])]
            params = [f"{_type_name(p.type)} {p.name}" for p in (method.parameters or [])]
            ret = _type_name(method.return_type)
            sig = f"{ret} {method.name}({', '.join(params)})"
            http_method, route = extract_http_mapping(method.annotations or [], class_route_prefix)
            calls = _extract_method_calls(method, field_set | set(deps))

            methods.append(
                MethodInfo(
                    name=method.name,
                    signature=sig,
                    annotations=method_anns,
                    return_type=ret,
                    parameters=params,
                    summary=_heuristic_summary(method.name, ret, method_anns),
                    calls=calls,
                    http_method=http_method,
                    route=route,
                )
            )

        extends = type_decl.extends.name if type_decl.extends else ""
        implements = [i.name for i in (type_decl.implements or [])]

        feign_target = ""
        if is_feign_client(annotations):
            for ann in type_decl.annotations or []:
                if _annotation_name(ann) == "FeignClient":
                    feign_target = parse_annotation_value(ann, "name") or parse_annotation_value(ann, "value")

        return ClassInfo(
            package=package,
            name=class_name,
            fqn=fqn,
            file_path=str(file_path),
            annotations=annotations,
            extends=extends,
            implements=implements,
            imports=imports,
            dependencies=deps,
            methods=methods,
            fields=fields,
            is_controller=is_controller(annotations),
            is_service=is_service(annotations),
            is_repository=is_repository(annotations),
            is_feign_client=is_feign_client(annotations),
            feign_target=feign_target,
            class_route_prefix=class_route_prefix,
        )
    return None


def parse_config_file(file_path: Path) -> dict[str, Any]:
    """Parse YAML/properties into a flat text representation for indexing."""
    text = file_path.read_text(encoding="utf-8", errors="replace")
    return {
        "file_path": str(file_path),
        "text": text,
        "language": file_path.suffix.lstrip("."),
    }


def parse_markdown(file_path: Path) -> dict[str, Any]:
    text = file_path.read_text(encoding="utf-8", errors="replace")
    return {"file_path": str(file_path), "text": text, "language": "markdown"}
