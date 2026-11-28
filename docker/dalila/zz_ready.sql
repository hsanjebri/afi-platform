-- Runs after afi.sql (the entrypoint loads files in name order) and marks the end of the load:
-- the healthcheck of dalila-mariadb waits for this database.
CREATE DATABASE dalila_ready;
