-- Trail cameras and their photos (services/wildlife). Each user sees only their own.
-- Kept out of the public schema so Martin never publishes camera locations as tiles.
-- Idempotent: the wildlife service applies it at startup, so existing databases get it too.
SET client_min_messages = warning;

CREATE SCHEMA IF NOT EXISTS wildlife;

CREATE TABLE IF NOT EXISTS wildlife.cameras (
  id          bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  user_id     bigint NOT NULL,                     -- auth.users.id, from the gateway's X-User-Id
  name        text NOT NULL CHECK (length(name) BETWEEN 1 AND 60),
  geom        geometry(Point, 4326) NOT NULL,
  created_at  timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS cameras_user ON wildlife.cameras (user_id, id);

CREATE TABLE IF NOT EXISTS wildlife.photos (
  id            bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  camera_id     bigint NOT NULL REFERENCES wildlife.cameras (id) ON DELETE CASCADE,
  user_id       bigint NOT NULL,
  uploaded_at   timestamptz NOT NULL DEFAULT now(),
  content_type  text NOT NULL,                     -- image/jpeg or image/png
  image         bytea NOT NULL,                    -- at most 5 MB; the web app sends about 0.3 MB
  result        jsonb NOT NULL                     -- {"animals": [...], "labels": [...]} from Rekognition
);
CREATE INDEX IF NOT EXISTS photos_camera ON wildlife.photos (camera_id, uploaded_at DESC);
CREATE INDEX IF NOT EXISTS photos_user ON wildlife.photos (user_id);
