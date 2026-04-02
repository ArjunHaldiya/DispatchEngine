-- Run automatically by Postgres on first startup (via docker-entrypoint-initdb.d).
-- These extensions must exist before Alembic migrations run.

-- uuid-ossp: provides uuid_generate_v4() used as default for primary keys
CREATE EXTENSION IF NOT EXISTS "uuid-ossp";

-- pg_trgm: trigram index support — useful for fast ILIKE text searches
-- (e.g., searching merchants by name)
CREATE EXTENSION IF NOT EXISTS "pg_trgm";
