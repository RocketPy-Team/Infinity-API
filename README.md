# Infinity-API

[![Ask DeepWiki](https://img.shields.io/badge/Ask-DeepWiki-2563EB?logo=bookstack&logoColor=white)](https://deepwiki.com/RocketPy-Team/Infinity-API)

- API: https://api.rocketpy.org/
- MCP Server: https://api.rocketpy.org/mcp/

## Capabilities
- Performs rocket simulations and returns simulation data
- Stores simulation input data in mongo-db

## Setup
- [Install uv](https://docs.astral.sh/uv/getting-started/installation/) (manages Python 3.12 via `.python-version`)
- [install mongodb-atlas](https://www.mongodb.com/try/download/community)
- Install dependencies: `uv sync`

### Windows Users
⚠️ **Known Issue**: `uvloop` is Linux/macOS only (automatically skipped on Windows in `pyproject.toml`). Use `uv run uvicorn src:app --reload --port 3000` (without `--loop uvloop`) or Docker when running locally on Windows.

## Development
- `make format`
- `make lint`
- `make test`
- `make clean`
- `make build`

## Starting the server
- Setup MONGODB_CONNECTION_STRING:
```
$ touch .env && echo MONGODB_CONNECTION_STRING="$ConnectionString" > .env
```

### Docker
- run docker compose: `docker-compose up --build -d`

### Standalone 
- Dev: `uv run fastapi dev src/api.py --port 3000` (or `uv run uvicorn src:app --reload --port 3000`)
- Prod: `uv run fastapi run src/api.py --port 3000` (or `uv run gunicorn -k uvicorn.workers.UvicornWorker src:app -b 0.0.0.0:3000`)

### FastAPI Cloud
- Entrypoint is configured in `pyproject.toml` (`[tool.fastapi] entrypoint = "src.api:app"`), with `.fastapicloudignore` excluding tests and container files.
- Continuous deployment runs via `.github/workflows/deploy.yml` using `uv run fastapi deploy`, strictly gated to published non-prerelease GitHub Releases.

## MCP Server
- Infinity-API ships an agent-first **FastMCP** server (`src/mcp/`) mounted directly on the FastAPI app with stateless Streamable HTTP (`stateless_http=True`) at both `/mcp` and `/mcp/`.
- **Curated Tools**: `list_presets`, `get_preset`, `validate_flight_design`, `simulate_flight_inline`, `compare_flight_variants`, `simulate_motor_inline`, `get_entity`, `save_entity`, `delete_entity`, `create_flight_from_references`, `simulate_saved_flight`, `get_flight_timeseries`, and `get_rocket_geometry_summary` (with MCP `ToolAnnotations`, SI-unit summaries, and downsampled curves; raw `.dill` binary and multipart upload routes are intentionally excluded).
- **Resources & Templates**: `rocketpy://guide/conventions`, `rocketpy://schemas/{entity_type}`, `rocketpy://presets`, `rocketpy://presets/{preset_name}`, and `rocketpy://flights/{flight_id}/{summary,kml,notebook,rpy}`.
- **Prompts**: `design_rocket_mission`, `analyze_flight_safety`, and `optimize_parameter_sweep`.

## Project structure
```
├── README.md
├── pyproject.toml
├── uv.lock
│   
├── src
│   ├── api.py          # main FastAPI + MCP ASGI app
│   ├── secrets.py      # env / .env secret access
│   ├── telemetry.py    # OpenTelemetry / Uptrace initialization
│   │   
│   ├── controllers
│   │   ├── interface.py
│   │   ├── environment.py
│   │   ├── flight.py
│   │   ├── motor.py
│   │   └── rocket.py
│   │   
│   ├── services 
│   │   ├── environment.py
│   │   ├── flight.py
│   │   ├── motor.py
│   │   └── rocket.py
│   │   
│   ├── routes 
│   │   ├── environment.py
│   │   ├── flight.py
│   │   ├── motor.py
│   │   └── rocket.py
│   │   
│   ├── repositories
│   │   ├── interface.py
│   │   ├── environment.py
│   │   ├── flight.py
│   │   ├── motor.py
│   │   └── rocket.py
│   │   
│   ├── models
│   │   ├── interface.py
│   │   ├── environment.py
│   │   ├── flight.py
│   │   ├── motor.py
│   │   ├── rocket.py
│   │   │   
│   │   └── sub
│   │       ├── aerosurfaces.py
│   │       └── tanks.py
│   │   
│   └── views
│       ├── interface.py
│       ├── environment.py
│       ├── flight.py
│       ├── motor.py
│       └── rocket.py
│   
└── tests
```

## DOCS
- OpenAPI standard: [https://api.rocketpy.org/redoc](https://api.rocketpy.org/redoc)
- Swagger UI: [https://api.rocketpy.org/docs](https://api.rocketpy.org/docs)

## API Flowchart
General API workflow. Current available models are: Environment, Flight, Rocket and Motor.

### CRUD
```mermaid
sequenceDiagram
    participant User
    participant API
    participant MongoDB

    User ->> API: POST /model    
    API ->> MongoDB: Persist API Model as a document
    MongoDB -->> API: Model ID
    API -->> User: 201 ModelCreated View

    User ->> API: GET /model/:id
    API ->> MongoDB: Read API Model document
    MongoDB -->> API: API Model document
    API -->> User: 200 API ModelView

    User ->> API: PUT /model/:id
    API ->> MongoDB: Update API Model document
    API -->> User: 204

    User ->> API: DELETE /model/:id
    API ->> MongoDB: Delete API Model document
    MongoDB -->> API: Deletion Confirmation
    API -->> User: 204

```

### Simulating and extracting RocketPY native classes
```mermaid
sequenceDiagram
    participant User
    participant API
    participant MongoDB
    participant RocketPy lib

    User ->> API: GET model/:id/simulate/
    API -->> MongoDB: Retrieve API Model document
    MongoDB -->> API: API Model document 
    API ->> RocketPy: Initialize RocketPy native class and simulate
    RocketPy lib -->> API: Simulation Results
    API -->> User: Simulation Results

    User ->> API: GET /model/:id/rocketpy
    API -->> MongoDB: Retrieve API Model document
    MongoDB -->> API: API Model document 
    API ->> RocketPy: Initialize RocketPy native class
    RocketPy lib -->> API: RocketPy native class
    API -->> User: RocketPy native class as .dill binary (amd64)
```
