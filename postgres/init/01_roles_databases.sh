#!/bin/bash
# First-boot only (docker-entrypoint-initdb.d runs when the data volume is empty).
# Creates the application role and the two databases Control Tower uses.
# DB_PASSWORD is passed to the container from .env (same value the services use).
set -euo pipefail

: "${DB_PASSWORD:?DB_PASSWORD must be set for the postgres container (see .env)}"

# Escape single quotes in the password for the SQL literal.
PW="${DB_PASSWORD//\'/\'\'}"

psql -v ON_ERROR_STOP=1 -U postgres <<-SQL
    CREATE ROLE csnx LOGIN PASSWORD '${PW}';
    CREATE DATABASE ct_config OWNER csnx ENCODING 'UTF8';
    CREATE DATABASE ct_data   OWNER csnx ENCODING 'UTF8';
SQL

echo "init: role csnx and databases ct_config, ct_data created"
