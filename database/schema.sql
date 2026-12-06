CREATE TABLE IF NOT EXISTS studio_order (
    code TEXT NOT NULL PRIMARY KEY,
    client TEXT NOT NULL CHECK (length(trim(client)) > 0),
    title TEXT NOT NULL CHECK (length(trim(title)) > 0)
);

CREATE TABLE IF NOT EXISTS deliverable (
    order_code TEXT NOT NULL,
    code TEXT NOT NULL,
    title TEXT NOT NULL CHECK (length(trim(title)) > 0),
    required_format TEXT NOT NULL CHECK (required_format IN ('PNG', 'JPEG')),
    PRIMARY KEY (order_code, code),
    FOREIGN KEY (order_code) REFERENCES studio_order(code)
);

CREATE TABLE IF NOT EXISTS artwork_version (
    order_code TEXT NOT NULL,
    deliverable_code TEXT NOT NULL,
    revision INTEGER NOT NULL CHECK (revision BETWEEN 1 AND 2147483647),
    file_name TEXT NOT NULL CHECK (length(file_name) > 0),
    sha256 TEXT NOT NULL CHECK (sha256 ~ '^[0-9a-f]{64}$'),
    state TEXT NOT NULL DEFAULT 'draft' CHECK (state IN ('draft', 'approved', 'superseded')),
    PRIMARY KEY (order_code, deliverable_code, revision),
    FOREIGN KEY (order_code, deliverable_code) REFERENCES deliverable(order_code, code)
);

CREATE UNIQUE INDEX IF NOT EXISTS one_approved_version
    ON artwork_version (order_code, deliverable_code)
    WHERE state = 'approved';

CREATE UNIQUE INDEX IF NOT EXISTS unique_revision_file
    ON artwork_version (order_code, deliverable_code, lower(file_name));

DO $constraints$
DECLARE
    padding CONSTANT text := U&'\0009\000A\000B\000C\000D\001C\001D\001E\001F\0020\0085\00A0\1680\2000\2001\2002\2003\2004\2005\2006\2007\2008\2009\200A\2028\2029\202F\205F\3000';
BEGIN
    IF NOT EXISTS (
        SELECT FROM pg_constraint
        WHERE conrelid = 'studio_order'::regclass AND conname = 'order_has_text'
    ) THEN
        EXECUTE format(
            'ALTER TABLE studio_order ADD CONSTRAINT order_has_text '
            'CHECK (length(btrim(client, %L)) > 0 AND length(btrim(title, %L)) > 0)',
            padding, padding
        );
    END IF;
    IF NOT EXISTS (
        SELECT FROM pg_constraint
        WHERE conrelid = 'deliverable'::regclass AND conname = 'deliverable_has_text'
    ) THEN
        EXECUTE format(
            'ALTER TABLE deliverable ADD CONSTRAINT deliverable_has_text '
            'CHECK (length(btrim(title, %L)) > 0)', padding
        );
    END IF;
    IF NOT EXISTS (
        SELECT FROM pg_constraint
        WHERE conrelid = 'studio_order'::regclass AND conname = 'order_code_valid'
    ) THEN
        ALTER TABLE studio_order ADD CONSTRAINT order_code_valid
            CHECK (code COLLATE "C" ~ '^[A-Z0-9][A-Z0-9_-]{0,31}$');
    END IF;
    IF NOT EXISTS (
        SELECT FROM pg_constraint
        WHERE conrelid = 'deliverable'::regclass AND conname = 'deliverable_code_valid'
    ) THEN
        ALTER TABLE deliverable ADD CONSTRAINT deliverable_code_valid
            CHECK (code COLLATE "C" ~ '^[A-Z0-9][A-Z0-9_-]{0,31}$');
    END IF;
    IF NOT EXISTS (
        SELECT FROM pg_constraint
        WHERE conrelid = 'artwork_version'::regclass AND conname = 'revision_file_name_valid'
    ) THEN
        ALTER TABLE artwork_version ADD CONSTRAINT revision_file_name_valid
            CHECK (file_name COLLATE "C" !~ '[\\/:*?"<>|[:cntrl:]]|[. ]$');
    END IF;
END
$constraints$;
