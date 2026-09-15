#!/bin/bash
# First-boot only. Restores the committed seeds (plain pg_dump output) into each
# database. ON_ERROR_STOP makes a bad seed fail the container instead of leaving
# a half-loaded database running.
set -euo pipefail

for db in ct_config ct_data; do
    if [ -f "/seed/$db.sql" ]; then
        echo "init: restoring /seed/$db.sql into $db"
        psql -v ON_ERROR_STOP=1 -U csnx -d "$db" -q -f "/seed/$db.sql"
        echo "init: $db restored"
    else
        echo "init: no seed for $db (/seed/$db.sql not found) -- database left empty"
    fi
done

# Encrypted named-connection credentials live outside git; restore them if this checkout has them.
if [ -f /seed/ct_config_connections.sql ]; then
    echo "init: restoring /seed/ct_config_connections.sql (connections rows)"
    psql -v ON_ERROR_STOP=1 -U csnx -d ct_config -q -f /seed/ct_config_connections.sql
else
    echo "init: no /seed/ct_config_connections.sql -- connections table left empty (re-create in the UI)"
fi
