"""Deployment manager for Docker, HTTP, and static deployments."""

import asyncio
import os
import shutil
import subprocess
import uuid
from pathlib import Path
from typing import Optional, Dict, Any
import docker
from docker.errors import DockerException

from .registry import (
    ServiceRegistry,
    ServiceInstance,
    DeploymentType,
    ServiceStatus,
    registry
)


class Deployer:
    """Manages deployments of various types."""

    def __init__(self, deployments_dir: str = "./deployments"):
        self.deployments_dir = Path(deployments_dir)
        self.deployments_dir.mkdir(exist_ok=True)
        self._docker_client: Optional[docker.DockerClient] = None
        self._running_processes: Dict[str, asyncio.subprocess.Process] = {}

    @property
    def docker_client(self) -> docker.DockerClient:
        """Get or create Docker client."""
        if self._docker_client is None:
            try:
                self._docker_client = docker.from_env()
            except DockerException:
                raise RuntimeError("Docker is not available")
        return self._docker_client

    async def deploy_docker(
        self,
        image: str,
        name: str,
        port: int,
        env: Optional[Dict[str, str]] = None,
        memory_limit: Optional[str] = None
    ) -> ServiceInstance:
        """Deploy a Docker container."""
        service_id = str(uuid.uuid4())[:8]
        host_port = self._find_free_port()

        try:
            container = self.docker_client.containers.run(
                image,
                detach=True,
                name=f"{name}-{service_id}",
                ports={f"{port}/tcp": host_port},
                environment=env or {},
                mem_limit=memory_limit,
                labels={
                    "deployment-lb": "true",
                    "service-id": service_id,
                    "service-name": name
                }
            )

            instance = ServiceInstance(
                id=service_id,
                name=name,
                deployment_type=DeploymentType.DOCKER,
                host="localhost",
                port=host_port,
                status=ServiceStatus.STARTING,
                metadata={
                    "image": image,
                    "container_port": port
                },
                health_check_url=f"http://localhost:{host_port}/health",
                container_id=container.id
            )

            await registry.register(instance)

            # Wait for service to be ready
            await asyncio.sleep(2)
            await registry.update_status(service_id, ServiceStatus.HEALTHY)

            return instance

        except Exception as e:
            raise RuntimeError(f"Failed to deploy Docker container: {e}")

    async def deploy_http(
        self,
        command: str,
        name: str,
        port: int,
        cwd: Optional[str] = None,
        env: Optional[Dict[str, str]] = None
    ) -> ServiceInstance:
        """Deploy an HTTP server process."""
        service_id = str(uuid.uuid4())[:8]
        host_port = self._find_free_port()

        # Modify command to use our port
        env_vars = env or {}
        env_vars["PORT"] = str(host_port)

        try:
            process = await asyncio.create_subprocess_shell(
                command,
                cwd=cwd,
                env={**os.environ, **env_vars},
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE
            )

            self._running_processes[service_id] = process

            instance = ServiceInstance(
                id=service_id,
                name=name,
                deployment_type=DeploymentType.HTTP,
                host="localhost",
                port=host_port,
                status=ServiceStatus.STARTING,
                metadata={
                    "command": command,
                    "cwd": cwd
                },
                health_check_url=f"http://localhost:{host_port}/health",
                process_id=process.pid
            )

            await registry.register(instance)

            # Wait for service to start
            await asyncio.sleep(1)
            await registry.update_status(service_id, ServiceStatus.HEALTHY)

            return instance

        except Exception as e:
            raise RuntimeError(f"Failed to deploy HTTP service: {e}")

    async def deploy_static(
        self,
        source_path: str,
        name: str,
        port: int = 8080
    ) -> ServiceInstance:
        """Deploy a static website."""
        service_id = str(uuid.uuid4())[:8]
        host_port = self._find_free_port()

        # Create deployment directory
        deploy_dir = self.deployments_dir / service_id
        deploy_dir.mkdir(exist_ok=True)

        # Copy static files
        source = Path(source_path)
        if source.is_dir():
            shutil.copytree(source, deploy_dir, dirs_exist_ok=True)
        else:
            shutil.copy2(source, deploy_dir)

        # Start Python HTTP server
        try:
            process = await asyncio.create_subprocess_exec(
                "python", "-m", "http.server", str(host_port),
                cwd=str(deploy_dir),
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE
            )

            self._running_processes[service_id] = process

            instance = ServiceInstance(
                id=service_id,
                name=name,
                deployment_type=DeploymentType.STATIC,
                host="localhost",
                port=host_port,
                status=ServiceStatus.STARTING,
                metadata={
                    "source_path": str(source_path),
                    "deploy_dir": str(deploy_dir)
                },
                process_id=process.pid
            )

            await registry.register(instance)

            # Wait for server to start
            await asyncio.sleep(1)
            await registry.update_status(service_id, ServiceStatus.HEALTHY)

            return instance

        except Exception as e:
            raise RuntimeError(f"Failed to deploy static site: {e}")

    async def undeploy(self, service_id: str) -> bool:
        """Remove a deployment."""
        instance = await registry.get(service_id)
        if not instance:
            return False

        await registry.update_status(service_id, ServiceStatus.STOPPING)

        try:
            if instance.deployment_type == DeploymentType.DOCKER and instance.container_id:
                try:
                    container = self.docker_client.containers.get(instance.container_id)
                    container.stop(timeout=10)
                    container.remove(force=True)
                except Exception:
                    pass

            elif instance.process_id and service_id in self._running_processes:
                process = self._running_processes[service_id]
                process.terminate()
                try:
                    await asyncio.wait_for(process.wait(), timeout=5.0)
                except asyncio.TimeoutError:
                    process.kill()
                del self._running_processes[service_id]

            # Clean up deployment directory for static sites
            if instance.deployment_type == DeploymentType.STATIC:
                deploy_dir = self.deployments_dir / service_id
                if deploy_dir.exists():
                    shutil.rmtree(deploy_dir)

            await registry.update_status(service_id, ServiceStatus.STOPPED)
            await registry.unregister(service_id)

            return True

        except Exception as e:
            await registry.update_status(service_id, ServiceStatus.UNHEALTHY)
            raise RuntimeError(f"Failed to undeploy service: {e}")

    def _find_free_port(self, start_port: int = 10000) -> int:
        """Find a free port starting from start_port."""
        import socket
        port = start_port
        while True:
            with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
                if s.connect_ex(('localhost', port)) != 0:
                    return port
                port += 1

    async def cleanup(self) -> None:
        """Clean up all deployments."""
        services = await registry.get_all()
        for service in services:
            try:
                await self.undeploy(service.id)
            except Exception:
                pass


# Global deployer instance
deployer = Deployer()
