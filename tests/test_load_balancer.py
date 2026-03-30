"""Tests for load balancer functionality."""

import asyncio
import pytest
from src.registry import ServiceInstance, DeploymentType, ServiceStatus, registry
from src.load_balancer import LoadBalancer, LoadBalancerConfig


@pytest.fixture
def lb():
    """Create a load balancer instance."""
    return LoadBalancer(LoadBalancerConfig(strategy="round_robin"))


@pytest.fixture
def sample_instances():
    """Create sample service instances."""
    return [
        ServiceInstance(
            id="svc1",
            name="test-service",
            deployment_type=DeploymentType.HTTP,
            host="localhost",
            port=8001,
            status=ServiceStatus.HEALTHY
        ),
        ServiceInstance(
            id="svc2",
            name="test-service",
            deployment_type=DeploymentType.HTTP,
            host="localhost",
            port=8002,
            status=ServiceStatus.HEALTHY
        ),
        ServiceInstance(
            id="svc3",
            name="other-service",
            deployment_type=DeploymentType.DOCKER,
            host="localhost",
            port=8003,
            status=ServiceStatus.UNHEALTHY
        )
    ]


@pytest.mark.asyncio
async def test_round_robin_selection(lb, sample_instances):
    """Test round-robin selection."""
    # Register instances
    for instance in sample_instances[:2]:  # Only healthy ones
        await registry.register(instance)

    # Get instances and verify round-robin
    results = []
    for _ in range(4):
        instance = await lb.get_next_instance("test-service")
        results.append(instance.id)

    # Should alternate between svc1 and svc2
    assert results[0] == "svc1"
    assert results[1] == "svc2"
    assert results[2] == "svc1"
    assert results[3] == "svc2"

    await registry.clear()


@pytest.mark.asyncio
async def test_random_selection():
    """Test random selection strategy."""
    lb = LoadBalancer(LoadBalancerConfig(strategy="random"))

    instances = [
        ServiceInstance(
            id=f"svc{i}",
            name="test",
            deployment_type=DeploymentType.HTTP,
            host="localhost",
            port=8000 + i,
            status=ServiceStatus.HEALTHY
        )
        for i in range(5)
    ]

    for instance in instances:
        await registry.register(instance)

    # Get multiple instances and verify we get results
    results = []
    for _ in range(10):
        instance = await lb.get_next_instance("test")
        if instance:
            results.append(instance.id)

    assert len(results) == 10
    # Should have variety in results (not guaranteed but highly likely)
    assert len(set(results)) > 1

    await registry.clear()


@pytest.mark.asyncio
async def test_no_healthy_instances(lb):
    """Test behavior when no healthy instances available."""
    result = await lb.get_next_instance("non-existent")
    assert result is None


@pytest.mark.asyncio
async def test_connection_counting(lb):
    """Test connection counting for least connections."""
    lb.config.strategy = "least_connections"

    instance = ServiceInstance(
        id="svc1",
        name="test",
        deployment_type=DeploymentType.HTTP,
        host="localhost",
        port=8001,
        status=ServiceStatus.HEALTHY
    )

    await registry.register(instance)

    # Increment connections
    lb.increment_connections("svc1")
    lb.increment_connections("svc1")

    assert lb._connection_counts["svc1"] == 2

    # Decrement connections
    lb.decrement_connections("svc1")

    assert lb._connection_counts["svc1"] == 1

    await registry.clear()
