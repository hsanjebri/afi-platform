# PostgreSQL 16 with PostGIS and pgvector made available (installed by migrations, not here).
# The base image's init script is removed: it would install postgis, postgis_topology,
# fuzzystrmatch and the tiger geocoder outside the migrations. kernel_0001 creates the two
# extensions the platform uses. /usr/local/bin/update-postgis.sh is left alone (only runs when invoked).
FROM postgis/postgis:16-3.6
RUN apt-get update \
 && apt-get install -y --no-install-recommends postgresql-16-pgvector \
 && rm -rf /var/lib/apt/lists/* \
 && rm -f /docker-entrypoint-initdb.d/10_postgis.sh
