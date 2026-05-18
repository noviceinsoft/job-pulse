CREATE TABLE IF NOT EXISTS job_postings (
    id              SERIAL          PRIMARY KEY,
    source          VARCHAR(30)     NOT NULL,
    external_id     VARCHAR(50)     NOT NULL,
    unique_key      VARCHAR(100)    NOT NULL UNIQUE,  -- source::external_id
    title           VARCHAR(300)    NOT NULL,
    company         VARCHAR(200)    NOT NULL,
    location        VARCHAR(100),
    salary_text     VARCHAR(100),
    url             TEXT,
    is_remote       BOOLEAN         DEFAULT FALSE,
    tags            TEXT[],         -- array: {'data_engineer','python_required'}
    status          VARCHAR(20)     NOT NULL DEFAULT 'active',
    content_hash    CHAR(64)        NOT NULL,
    posted_date     DATE,
    first_seen_at   TIMESTAMPTZ     NOT NULL DEFAULT NOW(),
    last_seen_at    TIMESTAMPTZ     NOT NULL DEFAULT NOW(),
    expired_at      TIMESTAMPTZ
);

CREATE TABLE IF NOT EXISTS refresh_log (
    id              SERIAL          PRIMARY KEY,
    run_at          TIMESTAMPTZ     NOT NULL DEFAULT NOW(),
    total_fetched   INTEGER         NOT NULL,
    total_new       INTEGER         NOT NULL,
    total_updated   INTEGER         NOT NULL,
    total_expired   INTEGER         NOT NULL,
    total_skipped   INTEGER         NOT NULL,
    duration_ms     INTEGER         NOT NULL,
    status          VARCHAR(20)     NOT NULL DEFAULT 'success',
    error_msg       TEXT
);

-- Most common query: jobs seen for the first time today
CREATE INDEX IF NOT EXISTS idx_jobs_status_seen
    ON job_postings (status, last_seen_at DESC);

-- Filter theo tag: scrum_master, data_engineer, v.v.
CREATE INDEX IF NOT EXISTS idx_jobs_tags
    ON job_postings USING GIN (tags);

-- Filter theo source
CREATE INDEX IF NOT EXISTS idx_jobs_source
    ON job_postings (source, status);
