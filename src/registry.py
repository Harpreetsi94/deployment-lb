"""Service registry for tracking active deployments."""

import asyncio
from datetime import datetime
from enum import Enum
from typing import Dict, List, Optional, Any
from dataclasses import dataclass, field


class DeploymentType(str, Enum):
    """Types of deployments supported."""
    DOCKER = "docker"
    HTTP = "http"
    STATIC = "static"


class ServiceStatus(str, Enum):
    """Service health status."""
    HEALTHY = "healthy"
    UNHEALTHY = "unhealthy"
    STARTING = "starting"
    STOPPING = "stopping"
    STOPPED = "stopped"


@dataclass
class ServiceInstance:
    """Represents a deployed service instance."""
    id: str
    name: str
    deployment_type: DeploymentType
    host: str
    port: int
    status: ServiceStatus = ServiceStatus.STARTING
    metadata: Dict[str, Any] = field(default_factory=dict)
    created_at: datetime = field(default_factory=datetime.utcnow)
    last_health_check: Optional[datetime] = None
    health_check_url: Optional[str] = None
    process_id: Optional[int] = None
    container_id: Optional[str] = None

    @property
    def url(self) -> str:
        """Get the full URL for this service."""
        return f"http://{self.host}:{self.port}"


class ServiceRegistry:
    """Thread-safe in-memory registry for service instances."""

    def __init__(self):
        self._services: Dict[str, ServiceInstance] = {}
        self._lock = asyncio.Lock()

    async def register(self, instance: ServiceInstance) -> None:
        """Register a new service instance."""
        async with self._lock:
            self._services[instance.id] = instance

    async def unregister(self, service_id: str) -> Optional[ServiceInstance]:
        """Unregister a service instance."""
        async with self._lock:
            return self._services.pop(service_id, None)

    async def get(self, service_id: str) -> Optional[ServiceInstance]:
        """Get a service instance by ID."""
        async with self._lock:
            return self._services.get(service_id)

    async def get_all(self) -> List[ServiceInstance]:
        """Get all registered service instances."""
        async with self._lock:
            return list(self._services.values())

    async def get_healthy(self) -> List[ServiceInstance]:
        """Get all healthy service instances."""
        async with self._lock:
            return [
                s for s in self._services.values()
                if s.status == ServiceStatus.HEALTHY
            ]

    async def get_by_type(self, deployment_type: DeploymentType) -> List[ServiceInstance]:
        """Get all services of a specific type."""
        async with self._lock:
            return [
                s for s in self._services.values()
                if s.deployment_type == deployment_type
            ]

    async def update_status(
        self,
        service_id: str,
        status: ServiceStatus
    ) -> Optional[ServiceInstance]:
        """Update the status of a service."""
        async with self._lock:
            service = self._services.get(service_id)
            if service:
                service.status = status
                service.last_health_check = datetime.utcnow()
            return service

    async def update_health_check_time(self, service_id: str) -> None:
        """Update the last health check timestamp."""
        async with self._lock:
            service = self._services.get(service_id)
            if service:
                service.last_health_check = datetime.utcnow()

    async def clear(self) -> None:
        """Clear all registered services."""
        async with self._lock:
            self._services.clear()


# Global registry instance
registry = ServiceRegistry()
