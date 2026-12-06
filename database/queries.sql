SELECT d.code, d.title, d.required_format, v.revision, v.file_name, v.sha256
FROM deliverable AS d
LEFT JOIN artwork_version AS v
    ON v.order_code = d.order_code
    AND v.deliverable_code = d.code
    AND v.state = 'approved'
WHERE d.order_code = :'order_code'
ORDER BY d.code COLLATE "C";

SELECT d.code, d.title
FROM deliverable AS d
WHERE d.order_code = :'order_code' AND NOT EXISTS (
    SELECT 1
    FROM artwork_version AS v
    WHERE v.order_code = d.order_code
      AND v.deliverable_code = d.code
      AND v.state = 'approved'
)
ORDER BY d.code COLLATE "C";

SELECT v.revision, v.file_name, v.state
FROM artwork_version AS v
WHERE v.order_code = :'order_code' AND v.deliverable_code = :'deliverable_code'
ORDER BY v.revision;
