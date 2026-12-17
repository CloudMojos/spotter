COMPOSE := docker compose -f compose.yaml -f compose.local.yaml
STATIONS := $(COMPOSE) run --rm -T stations
MANAGE := $(COMPOSE) exec api python manage.py

.PHONY: up down rebuild ps logs django-logs migrate-logs db-logs \
        migrations makemigrations showmigrations migrate createsuperuser shell db \
        import-stations geocode-stations geocode_stations station-stats test-stations

up: .env
	$(COMPOSE) up -d

down:
	$(COMPOSE) down

rebuild: .env
	$(COMPOSE) up -d --build

.env:
	cp -n .env.example .env

ps:
	$(COMPOSE) ps -a

logs:
	$(COMPOSE) logs -f

django-logs:
	$(COMPOSE) logs -f api

migrate-logs:
	$(COMPOSE) logs -f migrate

db-logs:
	$(COMPOSE) logs -f db

migrations makemigrations:
	$(MANAGE) makemigrations

showmigrations:
	$(MANAGE) showmigrations

migrate: .env
	$(COMPOSE) run --rm migrate

createsuperuser:
	$(MANAGE) createsuperuser

shell:
	$(MANAGE) shell

db:
	$(COMPOSE) exec db sh -c 'psql -U "$$POSTGRES_USER" -d "$$POSTGRES_DB"'

import-stations: .env
	$(STATIONS) python manage.py import_stations data/fuel-prices-for-be-assessment.csv $(ARGS)

geocode-stations geocode_stations: .env
	$(STATIONS) python manage.py geocode_stations $(ARGS)

station-stats: .env
	$(STATIONS) python manage.py station_stats $(ARGS)

test-stations: .env
	$(STATIONS) python -m pytest -p no:cacheprovider --ds=core.settings apps/stations/tests integrations/tests $(ARGS)
