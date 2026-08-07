"""REST flow ontology builder — in-memory graph persisted as Solr fields."""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field

from ontology_ingest.parser.java_parser import ClassInfo, MethodInfo

logger = logging.getLogger(__name__)


@dataclass
class FlowStep:
    order: int
    layer: str
    symbol: str
    description: str = ""


@dataclass
class EndpointFlow:
    flow_name: str
    http_method: str
    route: str
    controller_fqn: str
    controller_method: str
    steps: list[FlowStep] = field(default_factory=list)
    cross_service: list[str] = field(default_factory=list)


def _layer_for_class(cls: ClassInfo) -> str:
    if cls.is_controller:
        return "controller"
    if cls.is_service:
        return "service"
    if cls.is_repository:
        return "repository"
    if cls.is_feign_client:
        return "external"
    return "class"


def _resolve_type_to_fqn(type_name: str, imports: list[str], all_classes: dict[str, ClassInfo]) -> str | None:
    simple = type_name.split("<")[0].split(".")[-1].strip()
    for fqn, cls in all_classes.items():
        if cls.name == simple:
            return fqn
    for imp in imports:
        if imp.endswith(f".{simple}"):
            return imp
    return None


def _resolve_call(
    call: str,
    caller: ClassInfo,
    dep_map: dict[str, str],
    all_classes: dict[str, ClassInfo],
) -> str | None:
    """Resolve a method call like 'orderService.createOrder' to a target FQN."""
    if "." in call:
        qualifier, method = call.split(".", 1)
        dep_type = dep_map.get(qualifier)
        if dep_type:
            fqn = _resolve_type_to_fqn(dep_type, caller.imports, all_classes)
            if fqn:
                return fqn
    return None


def build_dependency_map(cls: ClassInfo) -> dict[str, str]:
    """Map field/param names to type names from imports + fields."""
    dep_map: dict[str, str] = {}
    for dep_name in cls.dependencies:
        # Heuristic: match field name to type by convention (orderService -> OrderService)
        camel = dep_name[0].upper() + dep_name[1:] if dep_name else ""
        for imp in cls.imports:
            if imp.endswith(camel) or imp.split(".")[-1].lower() == dep_name.lower():
                dep_map[dep_name] = imp.split(".")[-1]
                break
        if dep_name not in dep_map:
            dep_map[dep_name] = camel
    return dep_map


def trace_flow(
    endpoint_cls: ClassInfo,
    endpoint_method: MethodInfo,
    all_classes: dict[str, ClassInfo],
    max_depth: int = 8,
) -> EndpointFlow:
    flow_name = f"{endpoint_method.http_method} {endpoint_method.route}"
    flow = EndpointFlow(
        flow_name=flow_name,
        http_method=endpoint_method.http_method,
        route=endpoint_method.route,
        controller_fqn=endpoint_cls.fqn,
        controller_method=endpoint_method.name,
    )

    visited: set[str] = set()
    order = 0

    def add_step(layer: str, symbol: str, desc: str = "") -> None:
        nonlocal order
        order += 1
        flow.steps.append(FlowStep(order=order, layer=layer, symbol=symbol, description=desc))

    add_step("controller", f"{endpoint_cls.fqn}#{endpoint_method.name}", endpoint_method.summary)

    dep_map = build_dependency_map(endpoint_cls)
    queue: list[tuple[ClassInfo, MethodInfo | None, int]] = [(endpoint_cls, endpoint_method, 0)]

    while queue:
        current_cls, current_method, depth = queue.pop(0)
        if depth >= max_depth:
            continue
        key = f"{current_cls.fqn}:{current_method.name if current_method else ''}"
        if key in visited:
            continue
        visited.add(key)

        calls = current_method.calls if current_method else []
        for call in calls:
            target_fqn = _resolve_call(call, current_cls, dep_map, all_classes)
            if not target_fqn or target_fqn not in all_classes:
                # Check for Feign / external patterns
                if "restTemplate" in call.lower() or "webclient" in call.lower():
                    flow.cross_service.append(call)
                    add_step("external", call, "HTTP call via RestTemplate/WebClient")
                continue

            target_cls = all_classes[target_fqn]
            layer = _layer_for_class(target_cls)

            if target_cls.is_feign_client:
                flow.cross_service.append(target_cls.feign_target or target_cls.fqn)
                add_step("external", f"{target_cls.fqn} (Feign -> {target_cls.feign_target})", "Cross-service call")
            else:
                method_name = call.split(".")[-1] if "." in call else call
                add_step(layer, f"{target_cls.fqn}#{method_name}")

            # Find matching method in target class
            target_method = next((m for m in target_cls.methods if m.name == call.split(".")[-1]), None)
            if target_method:
                queue.append((target_cls, target_method, depth + 1))

    return flow


def flow_to_mermaid(flow: EndpointFlow) -> str:
    lines = ["sequenceDiagram"]
    participants: dict[str, str] = {}
    pid = 0

    def participant(symbol: str) -> str:
        nonlocal pid
        short = symbol.split("#")[0].split(".")[-1]
        if short not in participants:
            participants[short] = f"P{pid}"
            pid += 1
            lines.insert(1, f"    participant {participants[short]} as {short}")
        return participants[short]

    prev = None
    for step in flow.steps:
        sym = step.symbol.split("#")[0]
        p = participant(step.symbol)
        method = step.symbol.split("#")[-1] if "#" in step.symbol else "call"
        if prev:
            lines.append(f"    {prev}->>{p}: {method}")
        else:
            lines.append(f"    Client->>{p}: {flow.http_method} {flow.route}")
        prev = p

    return "\n".join(lines)


def build_call_graph(all_classes: dict[str, ClassInfo]) -> dict[str, dict[str, list[str]]]:
    """Build callsOut / calledBy edges for all classes."""
    graph: dict[str, dict[str, list[str]]] = {
        fqn: {"callsOut": [], "calledBy": []} for fqn in all_classes
    }

    for fqn, cls in all_classes.items():
        dep_map = build_dependency_map(cls)
        for method in cls.methods:
            for call in method.calls:
                target = _resolve_call(call, cls, dep_map, all_classes)
                if target and target in graph:
                    edge = f"{target}#{call.split('.')[-1]}"
                    if edge not in graph[fqn]["callsOut"]:
                        graph[fqn]["callsOut"].append(edge)
                    caller_edge = f"{fqn}#{method.name}"
                    if caller_edge not in graph[target]["calledBy"]:
                        graph[target]["calledBy"].append(caller_edge)

    return graph
