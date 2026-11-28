# PostgreSQL 16 with PostGIS and pgvector made available (installed by migrations, not here).
# The base image's init script is removed: it would install postgis, postgis_topology,
# fuzzystrmatch and the tiger geocoder outside the migrations. kernel_0001 creates the two
# extensions the platform uses. /usr/local/bin/update-postgis.sh is left alone (only runs when invoked).
# The server runs as `postgres` (the base entrypoint drops root): do not set `user:` in Compose.
FROM postgis/postgis:16-3.6@sha256:d07ce3f06f657b6516c7511412232e97174d7e9dcf4c9fe520109b682b44a201
RUN apt-get update \
 && apt-get install -y --no-install-recommends postgresql-16-pgvector \
 && rm -rf /var/lib/apt/lists/* \
 && rm -f /docker-entrypoint-initdb.d/10_postgis.sh
# marks the stack's database in the catalogue (read by the data command)
COPY initdb/20-afi-stack-marker.sh /docker-entrypoint-initdb.d/20-afi-stack-marker.sh
