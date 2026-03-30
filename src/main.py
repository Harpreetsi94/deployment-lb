"""FastAPI application for deployment load balancer."""

import asyncio
from contextlib import asynccontextmanager
from typing import Optional, List, Dict, Any

from fastapi import FastAPI, HTTPException, BackgroundTasks, Request
from fastapi.responses import StreamingResponse, FileResponse
from pydantic import BaseModel, Field
import httpx

from .registry import ServiceInstance, ServiceStatus, DeploymentType, registry
from .load_balancer import LoadBalancerConfig, load_balancer
from .deployer import deployer


# Request/Response Models
class DockerDeployRequest(BaseModel):
    image: str = Field(..., description="Docker image to deploy")
    name: str = Field(..., description="Service name")
    port: int = Field(80, description="Container port to expose")
    env: Optional[Dict[str, str]] = Field(None, description="Environment variables")
    memory_limit: Optional[str] = Field(None, description="Memory limit (e.g., '512m')")


class HTTPDeployRequest(BaseModel):
    command: str = Field(..., description="Command to start the HTTP server")
    name: str = Field(..., description="Service name")
    port: int = Field(..., description="Port the server listens on")
    cwd: Optional[str] = Field(None, description="Working directory")
    env: Optional[Dict[str, str]] = Field(None, description="Environment variables")


class StaticDeployRequest(BaseModel):
    source_path: str = Field(..., description="Path to static files")
    name: str = Field(..., description="Service name")
    port: int = Field(8080, description="Port to serve on")


class ServiceResponse(BaseModel):
    id: str
    name: str
    deployment_type: str
    host: str
    port: int
    status: str
    url: str
    created_at: str
    last_health_check: Optional[str] = None


class LoadBalancerConfigRequest(BaseModel):
    strategy: str = Field("round_robin", description="round_robin, random, or least_connections")
    health_check_interval: int = Field(10, description="Health check interval in seconds")


# Lifespan context manager
@asynccontextmanager
async def lifespan(app: FastAPI):
    """Manage application lifespan."""
    # Startup
    asyncio.create_task(load_balancer.start_health_monitoring())
    yield
    # Shutdown
    await deployer.cleanup()
    await load_balancer.close()


app = FastAPI(
    title="Deployment Load Balancer",
    description="Auto-scaling deployment system with load balancing",
    version="1.0.0",
    lifespan=lifespan
)


# Helper functions
def instance_to_response(instance: ServiceInstance) -> ServiceResponse:
    """Convert ServiceInstance to ServiceResponse."""
    return ServiceResponse(
        id=instance.id,
        name=instance.name,
        deployment_type=instance.deployment_type.value,
        host=instance.host,
        port=instance.port,
        status=instance.status.value,
        url=instance.url,
        created_at=instance.created_at.isoformat(),
        last_health_check=instance.last_health_check.isoformat() if instance.last_health_check else None
    )


# API Endpoints
@app.get("/")
async def root():
    """Root endpoint."""
    return {
        "message": "Deployment Load Balancer",
        "version": "1.0.0",
        "docs": "/docs"
    }


@app.get("/health")
async def health_check():
    """System health check."""
    services = await registry.get_all()
    healthy = await registry.get_healthy()
    return {
        "status": "healthy",
        "total_services": len(services),
        "healthy_services": len(healthy)
    }


# Deployment Endpoints
@app.post("/deploy/docker", response_model=ServiceResponse)
async def deploy_docker_endpoint(request: DockerDeployRequest):
    """Deploy a Docker container."""
    try:
        instance = await deployer.deploy_docker(
            image=request.image,
            name=request.name,
            port=request.port,
            env=request.env,
            memory_limit=request.memory_limit
        )
        return instance_to_response(instance)
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@app.post("/deploy/http", response_model=ServiceResponse)
async def deploy_http_endpoint(request: HTTPDeployRequest):
    """Deploy an HTTP server process."""
    try:
        instance = await deployer.deploy_http(
            command=request.command,
            name=request.name,
            port=request.port,
            cwd=request.cwd,
            env=request.env
        )
        return instance_to_response(instance)
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@app.post("/deploy/static", response_model=ServiceResponse)
async def deploy_static_endpoint(request: StaticDeployRequest):
    """Deploy a static website."""
    try:
        instance = await deployer.deploy_static(
            source_path=request.source_path,
            name=request.name,
            port=request.port
        )
        return instance_to_response(instance)
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@app.delete("/deploy/{service_id}")
async def undeploy_endpoint(service_id: str):
    """Remove a deployment."""
    success = await deployer.undeploy(service_id)
    if not success:
        raise HTTPException(status_code=404, detail="Service not found")
    return {"message": f"Service {service_id} undeployed successfully"}


# Service Management Endpoints
@app.get("/services", response_model=List[ServiceResponse])
async def list_services(deployment_type: Optional[str] = None):
    """List all deployed services."""
    if deployment_type:
        try:
            dtype = DeploymentType(deployment_type)
            services = await registry.get_by_type(dtype)
        except ValueError:
            raise HTTPException(status_code=400, detail="Invalid deployment type")
    else:
        services = await registry.get_all()

    return [instance_to_response(s) for s in services]


@app.get("/services/{service_id}", response_model=ServiceResponse)
async def get_service(service_id: str):
    """Get details of a specific service."""
    service = await registry.get(service_id)
    if not service:
        raise HTTPException(status_code=404, detail="Service not found")
    return instance_to_response(service)


@app.post("/services/{service_id}/health-check")
async def manual_health_check(service_id: str):
    """Manually trigger a health check."""
    service = await registry.get(service_id)
    if not service:
        raise HTTPException(status_code=404, detail="Service not found")

    is_healthy = await load_balancer.check_health(service)
    return {
        "service_id": service_id,
        "healthy": is_healthy,
        "status": service.status.value
    }


# Load Balancer Endpoints
@app.post("/lb/config")
async def configure_lb(config: LoadBalancerConfigRequest):
    """Configure load balancer settings."""
    load_balancer.config = LoadBalancerConfig(
        strategy=config.strategy,
        health_check_interval=config.health_check_interval
    )
    return {
        "strategy": config.strategy,
        "health_check_interval": config.health_check_interval
    }


@app.get("/lb/config")
async def get_lb_config():
    """Get current load balancer configuration."""
    return {
        "strategy": load_balancer.config.strategy,
        "health_check_interval": load_balancer.config.health_check_interval
    }


# Proxy Endpoint - Routes traffic to backend services
@app.api_route("/proxy/{service_name}/{path:path}", methods=["GET", "POST", "PUT", "DELETE", "PATCH", "OPTIONS", "HEAD"])
async def proxy_request(request: Request, service_name: str, path: str = ""):
    """Proxy request to a backend service with load balancing."""
    instance = await load_balancer.get_next_instance(service_name)

    if not instance:
        raise HTTPException(status_code=503, detail="No healthy instances available")

    # Build target URL
    target_url = f"{instance.url}/{path}"
    if request.query_params:
        target_url += f"?{request.query_params}"

    # Copy headers
    headers = dict(request.headers)
    headers.pop("host", None)

    # Get request body
    body = await request.body()

    # Track connection
    load_balancer.increment_connections(instance.id)

    try:
        async with httpx.AsyncClient() as client:
            response = await client.request(
                method=request.method,
                url=target_url,
                headers=headers,
                content=body,
                follow_redirects=True
            )

            return StreamingResponse(
                content=response.aiter_raw(),
                status_code=response.status_code,
                headers=dict(response.headers)
            )
    finally:
        load_balancer.decrement_connections(instance.id)


@app.api_route("/proxy/{path:path}", methods=["GET", "POST", "PUT", "DELETE", "PATCH", "OPTIONS", "HEAD"])
async def proxy_any_service(request: Request, path: str = ""):
    """Proxy request to any available service."""
    instance = await load_balancer.get_next_instance()

    if not instance:
        raise HTTPException(status_code=503, detail="No healthy instances available")

    target_url = f"{instance.url}/{path}"
    if request.query_params:
        target_url += f"?{request.query_params}"

    headers = dict(request.headers)
    headers.pop("host", None)
    body = await request.body()

    load_balancer.increment_connections(instance.id)

    try:
        async with httpx.AsyncClient() as client:
            response = await client.request(
                method=request.method,
                url=target_url,
                headers=headers,
                content=body,
                follow_redirects=True
            )

            return StreamingResponse(
                content=response.aiter_raw(),
                status_code=response.status_code,
                headers=dict(response.headers)
            )
    finally:
        load_balancer.decrement_connections(instance.id)


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=8000)
