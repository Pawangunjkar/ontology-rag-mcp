"""Unit tests for flow tracing."""

from ontology_ingest.ontology.flow_builder import build_call_graph, trace_flow
from ontology_ingest.parser.java_parser import ClassInfo, MethodInfo


def _make_class(fqn, name, is_controller=False, is_service=False, is_repository=False, methods=None, deps=None):
    return ClassInfo(
        package=".".join(fqn.split(".")[:-1]),
        name=name,
        fqn=fqn,
        file_path=f"/src/{name}.java",
        is_controller=is_controller,
        is_service=is_service,
        is_repository=is_repository,
        methods=methods or [],
        dependencies=deps or [],
        imports=[fqn.rsplit(".", 1)[0] + "." + (deps[0][0].upper() + deps[0][1:] if deps else "X")],
    )


def test_trace_flow_controller_to_service():
    order_method = MethodInfo(
        name="createOrder",
        signature="Order createOrder(OrderRequest)",
        http_method="POST",
        route="/api/orders",
        calls=["orderService.createOrder"],
    )
    service_method = MethodInfo(
        name="createOrder",
        signature="Order createOrder(OrderRequest)",
        calls=["orderRepository.save"],
    )
    repo_method = MethodInfo(name="save", signature="Order save(Order)", calls=[])

    controller = _make_class(
        "com.example.OrderController", "OrderController",
        is_controller=True, methods=[order_method], deps=["orderService"],
    )
    service = _make_class(
        "com.example.OrderService", "OrderService",
        is_service=True, methods=[service_method], deps=["orderRepository"],
    )
    repo = _make_class(
        "com.example.OrderRepository", "OrderRepository",
        is_repository=True, methods=[repo_method], deps=[],
    )

    all_classes = {
        controller.fqn: controller,
        service.fqn: service,
        repo.fqn: repo,
    }

    flow = trace_flow(controller, order_method, all_classes)
    assert flow.http_method == "POST"
    assert flow.route == "/api/orders"
    assert len(flow.steps) >= 1
    assert flow.steps[0].layer == "controller"


def test_build_call_graph():
    method = MethodInfo(name="doWork", signature="void doWork()", calls=["helper.run"])
    cls = _make_class("com.example.Worker", "Worker", is_service=True, methods=[method], deps=["helper"])
    graph = build_call_graph({cls.fqn: cls})
    assert cls.fqn in graph
