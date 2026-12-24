----------------------------------------
-- INPUTS
-- location: neighborhood
-- :nb_max_trip_distance, :nb_output_srid, :detour_max_ratio and
--      :detour_max_extra_length psql vars must be set before running this script,
--      e.g. psql -v nb_max_trip_distance=2680 -v nb_output_srid=2163 \
--              -v detour_max_ratio=1.25 -v detour_max_extra_length=250 \
--              -f connected_census_blocks.sql
----------------------------------------
DROP TABLE IF EXISTS generated.neighborhood_connected_census_blocks;

CREATE TABLE generated.neighborhood_connected_census_blocks (
    source_blockid20 VARCHAR(15),
    target_blockid20 VARCHAR(15),
    low_stress BOOLEAN,
    low_stress_cost INT,
    high_stress BOOLEAN,
    high_stress_cost INT
);

INSERT INTO generated.neighborhood_connected_census_blocks (
    source_blockid20, target_blockid20,
    low_stress, low_stress_cost, high_stress, high_stress_cost
)
WITH census_block_pairs AS (
    SELECT
        source.geoid20, -- noqa: AL08
        target.geoid20, -- noqa: AL08
        FALSE, -- noqa: AL03
        (
            SELECT MIN(ls.total_cost)
            FROM neighborhood_reachable_roads_low_stress AS ls
            WHERE
                ls.source_block = source.geoid20
                AND ls.target_road = ANY(target.road_ids)
        ) AS min_ls_total_cost,
        TRUE, -- noqa: AL03
        (
            SELECT MIN(hs.total_cost)
            FROM neighborhood_reachable_roads_high_stress AS hs
            WHERE
                hs.source_block = source.geoid20
                AND hs.target_road = ANY(target.road_ids)
        ) AS min_hs_total_cost
    FROM neighborhood_census_blocks AS source, -- noqa: RF04
        neighborhood_census_blocks AS target,  -- noqa: RF04
        neighborhood_boundary
    WHERE
        ST_Intersects(source.geom, neighborhood_boundary.geom)
        AND ST_DWithin(source.geom, target.geom, :nb_max_trip_distance)
)

SELECT * FROM census_block_pairs
WHERE min_ls_total_cost IS NOT NULL OR min_hs_total_cost IS NOT NULL;

-- set low_stress
-- A block always connects to itself. Two other blocks connect at low stress
-- when the low-stress route is at most detour_max_ratio times as long as the
-- shortest one, or at most detour_max_extra_length meters longer than it. Two
-- blocks sharing a low-stress road pass with a low-stress cost of 0.
UPDATE generated.neighborhood_connected_census_blocks
SET low_stress = TRUE
WHERE
    source_blockid20 = target_blockid20
    OR (
        low_stress_cost IS NOT NULL
        AND (
            low_stress_cost::FLOAT <= :detour_max_ratio * high_stress_cost
            OR low_stress_cost - high_stress_cost <= :detour_max_extra_length
        )
    );

-- indexes
CREATE UNIQUE INDEX idx_neighborhood_blockpairs
ON neighborhood_connected_census_blocks (
    source_blockid20, target_blockid20
);

CREATE INDEX IF NOT EXISTS idx_neighborhood_blockpairs_lstress
ON neighborhood_connected_census_blocks (
    source_blockid20, target_blockid20, low_stress
);

ANALYZE neighborhood_connected_census_blocks;

UPDATE generated.neighborhood_census_blocks ccb
SET reachable_blocks = (
    SELECT COUNT(*)
    FROM neighborhood_connected_census_blocks AS b
    WHERE b.source_blockid20 = ccb.geoid20
);
