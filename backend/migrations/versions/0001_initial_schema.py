"""Initial schema: the app's tables as they were when Alembic was introduced.

Written to be safe on a database that already has them (every statement is IF NOT EXISTS),
so databases created by the old app/schema.sql come under Alembic without any special step:
only what is missing is added. Migrations after this one are ordinary run-once scripts.

Revision ID: 0001
Revises:
Created: 2026-12-10
"""

from alembic import op

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None

SCHEMA = """
CREATE TABLE IF NOT EXISTS sources (
    id          BIGSERIAL PRIMARY KEY,
    type        TEXT NOT NULL CHECK (type IN ('manual_upload', 'chat_upload', 'sharepoint', 'onedrive')),
    name        TEXT NOT NULL UNIQUE,
    config      JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- A dataset is the "identifier" that groups many files (snapshots / increments).
CREATE TABLE IF NOT EXISTS datasets (
    id           BIGSERIAL PRIMARY KEY,
    name         TEXT NOT NULL UNIQUE,
    slug         TEXT NOT NULL UNIQUE,
    description  TEXT,
    created_at   TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS conversations (
    id          UUID PRIMARY KEY,               -- also the LangGraph thread_id
    title       TEXT,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    model       TEXT,                           -- the model picked for this chat; NULL = default
    reasoning   TEXT                            -- its setting (effort / thinking); NULL = default
);
ALTER TABLE conversations ADD COLUMN IF NOT EXISTS model     TEXT;
ALTER TABLE conversations ADD COLUMN IF NOT EXISTS reasoning TEXT;

CREATE TABLE IF NOT EXISTS files (
    id               BIGSERIAL PRIMARY KEY,
    scope            TEXT NOT NULL CHECK (scope IN ('drive', 'chat')),
    dataset_id       BIGINT REFERENCES datasets(id) ON DELETE CASCADE,
    conversation_id  UUID REFERENCES conversations(id) ON DELETE CASCADE,
    source_id        BIGINT NOT NULL REFERENCES sources(id),
    source_ref       TEXT,                       -- e.g. SharePoint item id later
    original_name    TEXT NOT NULL,
    file_type        TEXT NOT NULL,              -- extension without dot: xlsx, pdf, ...
    mime_type        TEXT,
    size_bytes       BIGINT NOT NULL,
    sha256           TEXT NOT NULL,
    snapshot_date    DATE,
    storage_path     TEXT NOT NULL,              -- relative to DATA_DIR
    status           TEXT NOT NULL DEFAULT 'processing'
                     CHECK (status IN ('processing', 'ready', 'partial', 'failed')),
    error            TEXT,
    warnings         JSONB NOT NULL DEFAULT '[]'::jsonb,
    uploaded_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    -- chat files: the user message they were sent with (0 = first); NULL = still in the composer
    message_index    INT,
    CONSTRAINT files_scope_fields_check CHECK (
        (scope = 'drive' AND dataset_id IS NOT NULL AND snapshot_date IS NOT NULL AND conversation_id IS NULL)
     OR (scope = 'chat'  AND conversation_id IS NOT NULL AND dataset_id IS NULL)
    )
);
ALTER TABLE files ADD COLUMN IF NOT EXISTS message_index INT;
CREATE INDEX IF NOT EXISTS files_dataset_idx      ON files (dataset_id, snapshot_date);
CREATE INDEX IF NOT EXISTS files_conversation_idx ON files (conversation_id);
CREATE INDEX IF NOT EXISTS files_sha_idx          ON files (sha256);

CREATE TABLE IF NOT EXISTS sheets (
    id           BIGSERIAL PRIMARY KEY,
    file_id      BIGINT NOT NULL REFERENCES files(id) ON DELETE CASCADE,
    sheet_name   TEXT NOT NULL,
    table_name   TEXT NOT NULL,                  -- normalised name used in SQL, e.g. regional_sales
    sheet_index  INT NOT NULL,
    header_row   INT,
    columns      JSONB NOT NULL DEFAULT '[]'::jsonb,   -- [{name, key, type}]
    row_count    INT NOT NULL DEFAULT 0,
    warnings     JSONB NOT NULL DEFAULT '[]'::jsonb
);
CREATE INDEX IF NOT EXISTS sheets_file_idx ON sheets (file_id);

CREATE TABLE IF NOT EXISTS sheet_rows (
    id        BIGSERIAL PRIMARY KEY,
    sheet_id  BIGINT NOT NULL REFERENCES sheets(id) ON DELETE CASCADE,
    row_num   INT NOT NULL,
    data      JSONB NOT NULL
);
CREATE INDEX IF NOT EXISTS sheet_rows_sheet_idx ON sheet_rows (sheet_id, row_num);
CREATE INDEX IF NOT EXISTS sheet_rows_data_idx  ON sheet_rows USING GIN (data);

-- Extracted text for non-spreadsheet files (PDF, DOCX, TXT ...)
CREATE TABLE IF NOT EXISTS file_texts (
    file_id     BIGINT PRIMARY KEY REFERENCES files(id) ON DELETE CASCADE,
    content     TEXT NOT NULL,
    char_count  INT NOT NULL
);

INSERT INTO sources (type, name) VALUES
    ('manual_upload', 'Manual upload'),
    ('chat_upload',   'Chat attachment')
ON CONFLICT (name) DO NOTHING;
"""


def upgrade() -> None:
    # exec_driver_sql: the SQL goes to the database as written (no bind-parameter parsing)
    op.get_bind().exec_driver_sql(SCHEMA)


def downgrade() -> None:
    raise NotImplementedError(
        "0001 is the starting point and can't be undone. To start over, drop the database "
        "and run scripts/init_db.py.")
