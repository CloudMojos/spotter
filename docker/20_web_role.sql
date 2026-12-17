-- Runs after PostGIS initialization, before the migration user creates Django tables.
\getenv web_password WEB_DB_PASSWORD
CREATE ROLE spotter_web LOGIN PASSWORD :'web_password';
GRANT USAGE ON SCHEMA public TO spotter_web;
ALTER DEFAULT PRIVILEGES IN SCHEMA public
    GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO spotter_web;
ALTER DEFAULT PRIVILEGES IN SCHEMA public
    GRANT USAGE, SELECT ON SEQUENCES TO spotter_web;
