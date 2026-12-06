BEGIN;

DO $check$
DECLARE
    test_code text := 'QA-' || upper(substr(md5(random()::text), 1, 24));
    saved integer;
BEGIN
    BEGIN
        INSERT INTO deliverable (order_code, code, title, required_format)
        VALUES (test_code, 'ART', 'Frame', 'PNG');
        RAISE EXCEPTION 'Missing order accepted';
    EXCEPTION WHEN foreign_key_violation THEN
        RAISE NOTICE '23503: missing order rejected';
    END;

    INSERT INTO studio_order (code, client, title) VALUES (test_code, 'Client', 'Test');
    INSERT INTO deliverable (order_code, code, title, required_format)
    VALUES (test_code, 'ART', 'Frame', 'PNG');
    INSERT INTO artwork_version (order_code, deliverable_code, revision, file_name, sha256, state)
    VALUES (test_code, 'ART', 1, 'one.png', repeat('a', 64), 'approved'),
           (test_code, 'ART', 2, 'two.png', repeat('b', 64), 'draft');

    BEGIN
        UPDATE deliverable SET required_format = 'BMP' WHERE order_code = test_code;
        RAISE EXCEPTION 'Invalid format accepted';
    EXCEPTION WHEN check_violation THEN
        RAISE NOTICE '23514: unsupported format rejected';
    END;

    BEGIN
        UPDATE artwork_version SET revision = 1 WHERE order_code = test_code AND revision = 2;
        RAISE EXCEPTION 'Duplicate revision accepted';
    EXCEPTION WHEN unique_violation THEN
        RAISE NOTICE '23505: duplicate revision rejected';
    END;

    BEGIN
        UPDATE artwork_version SET state = 'approved' WHERE order_code = test_code AND revision = 2;
        RAISE EXCEPTION 'Second approval accepted';
    EXCEPTION WHEN unique_violation THEN
        RAISE NOTICE '23505: second approval rejected';
    END;

    SELECT count(*) INTO saved FROM artwork_version
    WHERE order_code = test_code AND deliverable_code = 'ART'
      AND ((revision = 1 AND state = 'approved' AND file_name = 'one.png' AND sha256 = repeat('a', 64))
        OR (revision = 2 AND state = 'draft' AND file_name = 'two.png' AND sha256 = repeat('b', 64)));
    IF saved <> 2 THEN
        RAISE EXCEPTION 'Revision history changed after a failed write';
    END IF;
    RAISE NOTICE 'OK: approval and draft preserved';
END
$check$;

ROLLBACK;
