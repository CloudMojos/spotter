# Spotter

## Local development

From the repository root, start the local stack with Make and Docker Compose.

```sh
make up
make ps
```

`make up` copies `.env.example` to `.env` if missing and uses `compose.yaml`
with `compose.local.yaml`. PostgreSQL 17
initializes PostGIS, then `migrate` runs once and exits with code 0 before Django
starts. On Apple Silicon, Docker Desktop runs the database with amd64 emulation.

Run `make createsuperuser` and sign in at [Django admin](http://localhost:8000/admin/).
Changes under `core/` reload automatically.

| Command | Action |
| --- | --- |
| `make rebuild` | Rebuild and start the stack after dependency changes |
| `make logs` | Follow all services, or use `make django-logs`, `make migrate-logs`, or `make db-logs` |
| `make migrations` or `make makemigrations` | Generate Django migrations |
| `make showmigrations` | Show migration status |
| `make migrate` | Apply migrations using the one-shot migration service |
| `make shell` | Open the Django shell |
| `make db` | Open a PostgreSQL shell in the database container |
| `make down` | Stop the stack and retain the database volume |

## Fuel route planner

Open `/routing/` to plan a drive. The planner gets one route from Amazon
Location and uses PostGIS to project verified OPIS stations onto that route.
Python estimates travel between stops and minimizes fuel purchase cost.
The map displays the original route with separate markers for fuel stops.

| Variable | Purpose | Default |
| --- | --- | --- |
| `AWS_LOCATION_REGION` | Region for Places, Routes, and Maps | `us-east-1` |
| `AWS_LOCATION_SERVER_KEY` | Server key with Geocode, SearchText, and CalculateRoutes | Empty |
| `AWS_LOCATION_BROWSER_KEY` | Separate GetTile key restricted to the planner's website | Empty |
| `AWS_LOCATION_TIMEOUT_SECONDS` | Timeout for each provider request | `10` |
| `STATION_SEARCH_RADIUS_METERS` | PostGIS route corridor radius | `1609.344` (1 mile) |
| `ROUTING_SAFETY_BUFFER_MILES` | Fuel reserve expressed as driving range | `10` |

Use the same region for both keys. Set the values in the ignored `.env` file.
For local maps, allow the origin you actually use, such as
`http://localhost:8000/`, on the browser key. The server key goes only to the
API and station containers. [Amazon Location API keys](https://docs.aws.amazon.com/location/latest/developerguide/using-apikeys.html)

Send JSON to `POST /routing/optimize/` with `origin` and `destination` as US
addresses up to 200 characters, `[latitude, longitude]` pairs, or objects with
`latitude` and `longitude`. Optional fields are `mpg` (default 10),
`tank_capacity_gallons` (default 50), and `starting_fuel_gallons` (defaults
to the tank capacity). Distances use statute miles and fuel uses US gallons.

The response includes resolved endpoints, a GeoJSON LineString in longitude-first
order, estimated mileage including detours, fuel totals, and ordered purchases.
The default vehicle has a 500-mile maximum range and a 490-mile effective
planning range. Each fuel stop adds twice its lateral distance from the route.
Metadata identifies this distance model, the unverified station access, and
the external call counts. The optimizer makes one
CalculateRoutes request and one geocode per address. A 400 identifies invalid
input, a 422 reports a coverage gap, and a 503 identifies a provider or station
data failure.
[Amazon Location Routes](https://docs.aws.amazon.com/location/latest/developerguide/choose-routes-apis.html)

## Fuel station data

Place the assessment file at `data/fuel-prices-for-be-assessment.csv` in the checkout
where you run Compose. Git and Docker builds exclude the file. The one-shot `stations`
service mounts the host's `data/` directory read-only and uses the migration database
credentials. On EC2, the runtime `spotter_web` role can read station data for Django
admin and route queries. It has no writes to the dataset tables or access to the
provider-response cache.

| Variable | Purpose | Default |
| --- | --- | --- |
| `AWS_LOCATION_MAX_REQUESTS` | Outbound attempt budget per command, including retries | `2500` |

Local commands use Docker for Python, GDAL, and PostGIS. After setting up the local
stack, apply migrations, preview the file, import it, and check coverage:

```sh
make up
make migrate
make import-stations ARGS="--dry-run"
make import-stations
make station-stats
make test-stations
```

`import_stations` also accepts `--batch-size` and `--force`. By default an identical
SHA-256 is skipped. Forcing the import of a previously loaded file reactivates its
existing observations. Any malformed data row rejects the import and the previous
dataset stays active. A dry run parses and summarizes the file without querying the
database. Activation and materialized price updates commit together. Tests use a
separate PostgreSQL/PostGIS test database and mocked Amazon Location responses.

### Dataset findings and assumptions

The supplied file has 8,151 rows, 6,738 distinct OPIS IDs, 26 redundant rows with identical
CSV field values, 597 IDs with multiple decimal prices, and 227 IDs with name
variants. 

The importer accepts the 50 states and DC. The supplied US records cover the 48
contiguous states, with uneven representation. The file has 620 Canadian rows,
which are excluded. After removing the 26 exact duplicate
US rows, 7,505 observations remain for 6,626 US stations. Raw field values determine
duplicates, so differences in spelling or rack IDs can remain as separate observations
even when their prices are identical. Price values are parsed as decimals and retained
to eight places. The CSV provides no timestamps. The active price is the median of
distinct price values for each station in that dataset, rounded half up to eight
places when needed. Historical observations remain available in Django admin.

### Initial deployment

From the repository root, run:

```sh
docker compose -p spotter-aws -f compose.yaml -f compose.aws.yaml up -d --build
```

PostgreSQL initializes PostGIS and creates the restricted `spotter_web`
login through `docker/20_web_role.sql`. Migrations run using the database
owner before the application starts.

Caddy handles automatic HTTPS on ports 80 and 443. Gunicorn and PostgreSQL
remain internal to the Docker network. Database and certificate data persist
through named Docker volumes.

### Automatic deployment

GitHub Actions deploys the application on every push to `main` after
successful CI checks. The workflow connects to EC2 through SSH and runs:

```sh
git pull --ff-only origin main
docker compose -p spotter-aws -f compose.yaml -f compose.aws.yaml up -d --build
```

Configure the following GitHub Actions repository secrets:

| Secret | Description |
| --- | --- |
| `EC2_HOST` | EC2 public IP address or hostname |
| `EC2_USER` | SSH username |
| `EC2_SSH_KEY` | Private SSH deployment key |
| `EC2_KNOWN_HOSTS` | Verified SSH host key entry |

### Monitoring

```sh
docker compose -p spotter-aws -f compose.yaml -f compose.aws.yaml ps
docker compose -p spotter-aws -f compose.yaml -f compose.aws.yaml logs -f
```
