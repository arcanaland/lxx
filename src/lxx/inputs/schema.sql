-- The index of files under the input directories. It's a cache.

CREATE TABLE files (
    path     TEXT PRIMARY KEY,  -- absolute
    size     INTEGER NOT NULL,
    mtime_ns INTEGER NOT NULL,
    sha256   TEXT NOT NULL,
    basename TEXT NOT NULL,
    -- For images only
    pixels   TEXT,
    failure  TEXT
);

CREATE INDEX files_pixels ON files (pixels);
CREATE INDEX files_sha256 ON files (sha256);
