"""Unit tests for Java parser on synthetic source."""

from pathlib import Path

from ontology_ingest.parser.java_parser import parse_java_file

SAMPLE_JAVA = '''
package com.example.orders;

import org.springframework.web.bind.annotation.*;
import org.springframework.stereotype.Service;
import org.springframework.beans.factory.annotation.Autowired;

@RestController
@RequestMapping("/api/orders")
public class OrderController {

    @Autowired
    private OrderService orderService;

    @PostMapping
    public Order createOrder(@RequestBody OrderRequest request) {
        return orderService.createOrder(request);
    }

    @GetMapping("/{id}")
    public Order getOrder(@PathVariable Long id) {
        return orderService.findById(id);
    }
}
'''

SAMPLE_SERVICE = '''
package com.example.orders;

import org.springframework.stereotype.Service;
import org.springframework.beans.factory.annotation.Autowired;

@Service
public class OrderService {

    @Autowired
    private OrderRepository orderRepository;

    public Order createOrder(OrderRequest request) {
        return orderRepository.save(new Order(request));
    }

    public Order findById(Long id) {
        return orderRepository.findById(id).orElse(null);
    }
}
'''


def test_parse_controller(tmp_path):
    java_file = tmp_path / "OrderController.java"
    java_file.write_text(SAMPLE_JAVA)

    cls = parse_java_file(java_file, "orders")
    assert cls is not None
    assert cls.is_controller
    assert cls.name == "OrderController"
    assert cls.class_route_prefix == "/api/orders"
    assert len(cls.methods) == 2

    post_method = next(m for m in cls.methods if m.name == "createOrder")
    assert post_method.http_method == "POST"
    assert post_method.route == "/api/orders"
    assert "orderService.createOrder" in post_method.calls


def test_parse_service(tmp_path):
    java_file = tmp_path / "OrderService.java"
    java_file.write_text(SAMPLE_SERVICE)

    cls = parse_java_file(java_file, "orders")
    assert cls is not None
    assert cls.is_service
    assert "orderRepository" in cls.dependencies
