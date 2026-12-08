CREATE OR REPLACE FUNCTION low_order_segment_stress(
    bike_infra text,
    speed_limit integer,
    lanes integer
)
RETURNS integer
LANGUAGE sql
IMMUTABLE
AS $$
SELECT CASE
    -- protected bike lane
    WHEN bike_infra = 'track' THEN 1
    -- everything else follows the shared-lane rule
    WHEN lanes > 1 OR speed_limit > 25 THEN 3 
        ELSE 1
    END;
END;
$$;
