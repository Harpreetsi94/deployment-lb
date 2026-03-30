# Deployment Load Balancer

A Python/FastAPI-based deployment system with automatic load balancing for Docker containers, HTTP servers, and static websites.

## Features

- **Multi-Deployment Support**: Deploy Docker containers, HTTP servers, and static websites
- **Auto Load Balancing**: Round-robin, random, and least-connections strategies
- **Health Monitoring**: Automatic health checks with configurable intervals
- **Auto Failover**: Traffic automatically routed to healthy instances
- **REST API**: Full REST API for deployment management
- **Proxy Endpoint**: Single entry point for all load-balanced traffic

## Quick Start

### Installation

```bash
# Clone the repository
git clone <repository-url>
cd deployment-lb

# Install dependencies
pip install -r requirements.txt

# Run the server
uvicorn src.main:app --reload --port 8000
```

### Deploy a Docker Container

```bash
curl -X POST http://localhost:8000/deploy/docker \
  -H "Content-Type: application/json" \
  -d '{
    "image": "nginx:latest",
    "name": "web-server",
    "port": 80
  }'
```

### Deploy an HTTP Server

```bash
curl -X POST http://localhost:8000/deploy/http \
  -H "Content-Type: application/json" \
  -d '{
    "command": "python -m http.server 8001",
    "name": "static-server",
    "port": 8001
  }'
```

### Deploy a Static Website

```bash
curl -X POST http://localhost:8000/deploy/static \
  -H "Content-Type: application/json" \
  -d '{
    "source_path": "./my-website",
    "name": "my-site",
    "port": 8080
  }'
```

## API Endpoints

### System
- `GET /` - API info
- `GET /health` - System health status

### Deployments
- `POST /deploy/docker` - Deploy a Docker container
- `POST /deploy/http` - Deploy an HTTP server process
- `POST /deploy/static` - Deploy a static website
- `DELETE /deploy/{service_id}` - Remove a deployment

### Service Management
- `GET /services` - List all services
- `GET /services/{service_id}` - Get service details
- `POST /services/{service_id}/health-check` - Manual health check

### Load Balancer
- `GET /lb/config` - Get load balancer config
- `POST /lb/config` - Update load balancer config

### Proxy
- `/proxy/{service_name}/{path}` - Proxy to specific service
- `/proxy/{path}` - Proxy to any available service

## Load Balancer Configuration

Configure the load balancer strategy:

```bash
# Round-robin (default)
curl -X POST http://localhost:8000/lb/config \
  -H "Content-Type: application/json" \
  -d '{"strategy": "round_robin", "health_check_interval": 10}'

# Random selection
curl -X POST http://localhost:8000/lb/config \
  -H "Content-Type: application/json" \
  -d '{"strategy": "random"}'

# Least connections
curl -X POST http://localhost:8000/lb/config \
  -H "Content-Type: application/json" \
  -d '{"strategy": "least_connections"}'
```

## Architecture

```
┌─────────────┐     ┌──────────────┐     ┌─────────────────┐
│   Client    │────▶│ Load Balancer│────▶│ Service Registry│
└─────────────┘     └──────────────┘     └─────────────────┘
                            │
                            ▼
                     ┌──────────────┐
                     │ Health Check │
                     └──────────────┘
                            │
                            ▼
              ┌─────────────────────────┐
              │   Backend Services      │
              │ ┌─────┐ ┌─────┐ ┌────┐ │
              │ │Docker│ │HTTP │ │Static│ │
              │ └─────┘ └─────┘ └────┘ │
              └─────────────────────────┘
```

## Project Structure

```
deployment-lb/
├── src/
│   ├── __init__.py
│   ├── main.py           # FastAPI application
│   ├── registry.py       # Service registry
│   ├── load_balancer.py  # Load balancing logic
│   ├── deployer.py       # Deployment manager
│   └── health_checker.py # Health monitoring
├── tests/
├── requirements.txt
└── README.md
```

## Requirements

- Python 3.8+
- Docker (for container deployments)
- FastAPI
- Uvicorn

## License

MIT License
