CREATE TABLE IF NOT EXISTS account(id int PRIMARY KEY DEFAULT 1 CHECK(id=1), ig_id text, username text, picture text,
 token text, expires_at timestamptz, refreshed_at timestamptz DEFAULT now());
CREATE TABLE IF NOT EXISTS posts(id serial PRIMARY KEY, s3_key text, filename text, size bigint, duration real,
 caption text DEFAULT '', share_to_feed bool DEFAULT true, status text DEFAULT 'draft', scheduled_at timestamptz,
 container_id text, publish_attempted bool DEFAULT false, media_id text, error text,
 created_at timestamptz DEFAULT now(), published_at timestamptz);
