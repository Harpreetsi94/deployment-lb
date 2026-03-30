"""Load balancer with round-robin and health-aware routing."""

import asyncio
import itertools
import random
from typing import List, Optional, Callable
from dataclasses import dataclass
import httpx

from .registry import ServiceInstance, ServiceStatus, registry


@dataclass
class LoadBalancerConfig:
    """Configuration for load balancer."""
    strategy: str = "round_robin"  # round_robin, random, least_connections
    health_check_interval: int = 10  # seconds
    health_check_timeout: int = 5  # seconds
    unhealthy_threshold: int = 3


class LoadBalancer:
    """Load balancer with multiple routing strategies."""

    def __init__(self, config: LoadBalancerConfig = None):
        self.config = config or LoadBalancerConfig()
        self._counter = itertools.count()
        self._connection_counts: dict = {}
        self._http_client = httpx.AsyncClient(timeout=self.config.health_check_timeout)

    async def get_next_instance(self, service_name: str = None) -> Optional[ServiceInstance]:
        """Get the next healthy instance using configured strategy."""
        healthy_instances = await registry.get_healthy()

        if not healthy_instances:
            return None

        # Filter by service name if provided
        if service_name:
            healthy_instances = [
                s for s in healthy_instances
                if s.name == service_name
            ]

        if not healthy_instances:
            return None

        if self.config.strategy == "round_robin":
            return self._round_robin(healthy_instances)
        elif self.config.strategy == "random":
            return self._random_select(healthy_instances)
        elif self.config.strategy == "least_connections":
            return self._least_connections(healthy_instances)
        else:
            return self._round_robin(healthy_instances)

    def _round_robin(self, instances: List[ServiceInstance]) -> ServiceInstance:
        """Select instance using round-robin algorithm."""
        index = next(self._counter) % len(instances)
        return instances[index]

    def _random_select(self, instances: List[ServiceInstance]) -> ServiceInstance:
        """Select random instance."""
        return random.choice(instances)

    def _least_connections(self, instances: List[ServiceInstance]) -> ServiceInstance:
        """Select instance with least active connections."""
        return min(
            instances,
            key=lambda s: self._connection_counts.get(s.id, 0)
        )

    async def check_health(self, instance: ServiceInstance) -> bool:
        """Perform health check on an instance."""
        try:
            if instance.health_check_url:
                url = instance.health_check_url
            else:
                url = f"{instance.url}/health"

            response = await self._http_client.get(url)
            is_healthy = response.status_code == 200

            if is_healthy:
                await registry.update_status(instance.id, ServiceStatus.HEALTHY)
            else:
                await registry.update_status(instance.id, ServiceStatus.UNHEALTHY)

            return is_healthy
        except Exception:
            await registry.update_status(instance.id, ServiceStatus.UNHEALTHY)
            return False

    async def start_health_monitoring(self) -> None:
        """Start background health check loop."""
        while True:
            await self._run_health_checks()
            await asyncio.sleep(self.config.health_check_interval)

    async def _run_health_checks(self) -> None:
        """Run health checks on all registered services."""
        services = await registry.get_all()
        tasks = [self.check_health(s) for s in services]
        await asyncio.gather(*tasks, return_exceptions=True)

    def increment_connections(self, instance_id: str) -> None:
        """Increment connection count for an instance."""
        self._connection_counts[instance_id] = self._connection_counts.get(instance_id, 0) + 1

    def decrement_connections(self, instance_id: str) -> None:
        """Decrement connection count for an instance."""
        if instance_id in self._connection_counts:
            self._connection_counts[instance_id] = max(0, self._connection_counts[instance_id] - 1)

    async def close(self) -> None:
        """Close the HTTP client."""
        await self._http_client.aclose()


# Global load balancer instance
load_balancer = LoadBalancer()
