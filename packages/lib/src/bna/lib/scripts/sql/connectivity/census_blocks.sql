----------------------------------------
-- INPUTS
-- location: neighborhood
-- code to be run on table that has
-- been imported directly from US Census
-- blkpophu file
-- :nb_output_srid, :block_road_buffer, :block_road_min_length,
-- :block_road_min_inside_length and :block_road_min_band_share psql vars
-- must be set before running this script,
--      e.g. psql -v nb_output_srid=2163 -v block_road_buffer=15
--                -v block_road_min_length=30 -v block_road_min_inside_length=1
--                -v block_road_min_band_share=0.5 -f census_blocks.sql
----------------------------------------

ALTER TABLE neighborhood_census_blocks DROP COLUMN IF EXISTS road_ids; -- noqa: disable=LT05
ALTER TABLE neighborhood_census_blocks DROP COLUMN IF EXISTS pop_low_stress;
ALTER TABLE neighborhood_census_blocks DROP COLUMN IF EXISTS pop_high_stress;
ALTER TABLE neighborhood_census_blocks DROP COLUMN IF EXISTS pop_score;
ALTER TABLE neighborhood_census_blocks DROP COLUMN IF EXISTS emp_low_stress;
ALTER TABLE neighborhood_census_blocks DROP COLUMN IF EXISTS emp_high_stress;
ALTER TABLE neighborhood_census_blocks DROP COLUMN IF EXISTS emp_score;
ALTER TABLE neighborhood_census_blocks DROP COLUMN IF EXISTS schools_low_stress;
ALTER TABLE neighborhood_census_blocks DROP COLUMN IF EXISTS schools_high_stress;
ALTER TABLE neighborhood_census_blocks DROP COLUMN IF EXISTS schools_score;
ALTER TABLE neighborhood_census_blocks DROP COLUMN IF EXISTS universities_low_stress;
ALTER TABLE neighborhood_census_blocks DROP COLUMN IF EXISTS universities_high_stress;
ALTER TABLE neighborhood_census_blocks DROP COLUMN IF EXISTS universities_score;
ALTER TABLE neighborhood_census_blocks DROP COLUMN IF EXISTS colleges_low_stress;
ALTER TABLE neighborhood_census_blocks DROP COLUMN IF EXISTS colleges_high_stress;
ALTER TABLE neighborhood_census_blocks DROP COLUMN IF EXISTS colleges_score;
ALTER TABLE neighborhood_census_blocks DROP COLUMN IF EXISTS doctors_low_stress;
ALTER TABLE neighborhood_census_blocks DROP COLUMN IF EXISTS doctors_high_stress;
ALTER TABLE neighborhood_census_blocks DROP COLUMN IF EXISTS doctors_score;
ALTER TABLE neighborhood_census_blocks DROP COLUMN IF EXISTS dentists_low_stress;
ALTER TABLE neighborhood_census_blocks DROP COLUMN IF EXISTS dentists_high_stress;
ALTER TABLE neighborhood_census_blocks DROP COLUMN IF EXISTS dentists_score;
ALTER TABLE neighborhood_census_blocks DROP COLUMN IF EXISTS hospitals_low_stress;
ALTER TABLE neighborhood_census_blocks DROP COLUMN IF EXISTS hospitals_high_stress;
ALTER TABLE neighborhood_census_blocks DROP COLUMN IF EXISTS hospitals_score;
ALTER TABLE neighborhood_census_blocks DROP COLUMN IF EXISTS pharmacies_low_stress;
ALTER TABLE neighborhood_census_blocks DROP COLUMN IF EXISTS pharmacies_high_stress;
ALTER TABLE neighborhood_census_blocks DROP COLUMN IF EXISTS pharmacies_score;
ALTER TABLE neighborhood_census_blocks DROP COLUMN IF EXISTS retail_low_stress;
ALTER TABLE neighborhood_census_blocks DROP COLUMN IF EXISTS retail_high_stress;
ALTER TABLE neighborhood_census_blocks DROP COLUMN IF EXISTS retail_score;
ALTER TABLE neighborhood_census_blocks DROP COLUMN IF EXISTS supermarkets_low_stress;
ALTER TABLE neighborhood_census_blocks DROP COLUMN IF EXISTS supermarkets_high_stress;
ALTER TABLE neighborhood_census_blocks DROP COLUMN IF EXISTS supermarkets_score;
ALTER TABLE neighborhood_census_blocks DROP COLUMN IF EXISTS social_services_low_stress;
ALTER TABLE neighborhood_census_blocks DROP COLUMN IF EXISTS social_services_high_stress;
ALTER TABLE neighborhood_census_blocks DROP COLUMN IF EXISTS social_services_score;
ALTER TABLE neighborhood_census_blocks DROP COLUMN IF EXISTS parks_low_stress;
ALTER TABLE neighborhood_census_blocks DROP COLUMN IF EXISTS parks_high_stress;
ALTER TABLE neighborhood_census_blocks DROP COLUMN IF EXISTS parks_score;
ALTER TABLE neighborhood_census_blocks DROP COLUMN IF EXISTS trails_low_stress;
ALTER TABLE neighborhood_census_blocks DROP COLUMN IF EXISTS trails_high_stress;
ALTER TABLE neighborhood_census_blocks DROP COLUMN IF EXISTS trails_score;
ALTER TABLE neighborhood_census_blocks DROP COLUMN IF EXISTS community_centers_low_stress;
ALTER TABLE neighborhood_census_blocks DROP COLUMN IF EXISTS community_centers_high_stress;
ALTER TABLE neighborhood_census_blocks DROP COLUMN IF EXISTS community_centers_score;
ALTER TABLE neighborhood_census_blocks DROP COLUMN IF EXISTS transit_low_stress;
ALTER TABLE neighborhood_census_blocks DROP COLUMN IF EXISTS transit_high_stress;
ALTER TABLE neighborhood_census_blocks DROP COLUMN IF EXISTS transit_score;
ALTER TABLE neighborhood_census_blocks DROP COLUMN IF EXISTS overall_score;

ALTER TABLE neighborhood_census_blocks ADD COLUMN road_ids INTEGER[];
ALTER TABLE neighborhood_census_blocks ADD COLUMN pop_low_stress INT;
ALTER TABLE neighborhood_census_blocks ADD COLUMN pop_high_stress INT;
ALTER TABLE neighborhood_census_blocks ADD COLUMN pop_score FLOAT;
ALTER TABLE neighborhood_census_blocks ADD COLUMN emp_low_stress INT;
ALTER TABLE neighborhood_census_blocks ADD COLUMN emp_high_stress INT;
ALTER TABLE neighborhood_census_blocks ADD COLUMN emp_score FLOAT;
ALTER TABLE neighborhood_census_blocks ADD COLUMN schools_low_stress INT;
ALTER TABLE neighborhood_census_blocks ADD COLUMN schools_high_stress INT;
ALTER TABLE neighborhood_census_blocks ADD COLUMN schools_score FLOAT;
ALTER TABLE neighborhood_census_blocks ADD COLUMN universities_low_stress INT;
ALTER TABLE neighborhood_census_blocks ADD COLUMN universities_high_stress INT;
ALTER TABLE neighborhood_census_blocks ADD COLUMN universities_score FLOAT;
ALTER TABLE neighborhood_census_blocks ADD COLUMN colleges_low_stress INT;
ALTER TABLE neighborhood_census_blocks ADD COLUMN colleges_high_stress INT;
ALTER TABLE neighborhood_census_blocks ADD COLUMN colleges_score FLOAT;
ALTER TABLE neighborhood_census_blocks ADD COLUMN doctors_low_stress INT;
ALTER TABLE neighborhood_census_blocks ADD COLUMN doctors_high_stress INT;
ALTER TABLE neighborhood_census_blocks ADD COLUMN doctors_score FLOAT;
ALTER TABLE neighborhood_census_blocks ADD COLUMN dentists_low_stress INT;
ALTER TABLE neighborhood_census_blocks ADD COLUMN dentists_high_stress INT;
ALTER TABLE neighborhood_census_blocks ADD COLUMN dentists_score FLOAT;
ALTER TABLE neighborhood_census_blocks ADD COLUMN hospitals_low_stress INT;
ALTER TABLE neighborhood_census_blocks ADD COLUMN hospitals_high_stress INT;
ALTER TABLE neighborhood_census_blocks ADD COLUMN hospitals_score FLOAT;
ALTER TABLE neighborhood_census_blocks ADD COLUMN pharmacies_low_stress INT;
ALTER TABLE neighborhood_census_blocks ADD COLUMN pharmacies_high_stress INT;
ALTER TABLE neighborhood_census_blocks ADD COLUMN pharmacies_score FLOAT;
ALTER TABLE neighborhood_census_blocks ADD COLUMN retail_low_stress INT;
ALTER TABLE neighborhood_census_blocks ADD COLUMN retail_high_stress INT;
ALTER TABLE neighborhood_census_blocks ADD COLUMN retail_score FLOAT;
ALTER TABLE neighborhood_census_blocks ADD COLUMN supermarkets_low_stress INT;
ALTER TABLE neighborhood_census_blocks ADD COLUMN supermarkets_high_stress INT;
ALTER TABLE neighborhood_census_blocks ADD COLUMN supermarkets_score FLOAT;
ALTER TABLE neighborhood_census_blocks ADD COLUMN social_services_low_stress INT;
ALTER TABLE neighborhood_census_blocks ADD COLUMN social_services_high_stress INT;
ALTER TABLE neighborhood_census_blocks ADD COLUMN social_services_score FLOAT;
ALTER TABLE neighborhood_census_blocks ADD COLUMN parks_low_stress INT;
ALTER TABLE neighborhood_census_blocks ADD COLUMN parks_high_stress INT;
ALTER TABLE neighborhood_census_blocks ADD COLUMN parks_score FLOAT;
ALTER TABLE neighborhood_census_blocks ADD COLUMN trails_low_stress INT;
ALTER TABLE neighborhood_census_blocks ADD COLUMN trails_high_stress INT;
ALTER TABLE neighborhood_census_blocks ADD COLUMN trails_score FLOAT;
ALTER TABLE neighborhood_census_blocks ADD COLUMN community_centers_low_stress INT;
ALTER TABLE neighborhood_census_blocks ADD COLUMN community_centers_high_stress INT;
ALTER TABLE neighborhood_census_blocks ADD COLUMN community_centers_score FLOAT;
ALTER TABLE neighborhood_census_blocks ADD COLUMN transit_low_stress INT;
ALTER TABLE neighborhood_census_blocks ADD COLUMN transit_high_stress INT;
ALTER TABLE neighborhood_census_blocks ADD COLUMN transit_score FLOAT;
ALTER TABLE neighborhood_census_blocks ADD COLUMN overall_score FLOAT;
ALTER TABLE neighborhood_census_blocks ADD COLUMN reachable_blocks INT; -- noqa: enable=all

-- indexes
CREATE INDEX IF NOT EXISTS idx_neighborhood_geoid20
ON neighborhood_census_blocks (
    geoid20
);
CREATE INDEX IF NOT EXISTS idx_neighborhood_geom
ON neighborhood_census_blocks USING gist (
    geom
);
ANALYZE neighborhood_census_blocks;

------------------------------
-- add road_ids
------------------------------
ALTER TABLE neighborhood_census_blocks DROP COLUMN IF EXISTS tmp_geom_buffer;
ALTER TABLE neighborhood_census_blocks ADD COLUMN tmp_geom_buffer GEOMETRY (
    MULTIPOLYGON, :nb_output_srid
);

UPDATE neighborhood_census_blocks
SET tmp_geom_buffer = ST_Multi(ST_Buffer(geom, :block_road_buffer));
CREATE INDEX tsidx_neighborhood_cblockbuffgeoms
ON neighborhood_census_blocks USING gist (
    tmp_geom_buffer
);
ANALYZE neighborhood_census_blocks (tmp_geom_buffer);

UPDATE neighborhood_census_blocks
SET road_ids = array((
    SELECT ways.road_id
    FROM neighborhood_ways AS ways
    CROSS JOIN
        LATERAL ST_Length(
            ST_Intersection(
                neighborhood_census_blocks.tmp_geom_buffer, ways.geom
            )
        ) AS band (band_length)
    WHERE
        ST_Intersects(neighborhood_census_blocks.tmp_geom_buffer, ways.geom)
        -- The whole road, or enough of it, lies within the buffer.
        AND (
            ST_Contains(neighborhood_census_blocks.tmp_geom_buffer, ways.geom)
            OR band.band_length > :block_road_min_length
        )
        -- And the road enters the block, or lies mostly along it: a road that
        -- only passes the block's edge doesn't belong to the block.
        -- ST_MakeValid keeps an invalid block polygon from stopping the step,
        -- and ST_CollectionExtract(…, 3) drops the parts it collapses to lines,
        -- so that a road on such a line doesn't count as inside the block.
        AND (
            ST_Length(
                ST_Intersection(
                    ST_CollectionExtract(
                        ST_MakeValid(neighborhood_census_blocks.geom), 3
                    ),
                    ways.geom
                )
            ) >= :block_road_min_inside_length
            OR band.band_length
            >= :block_road_min_band_share * ST_Length(ways.geom)
        )
    ORDER BY ways.road_id
));

ALTER TABLE neighborhood_census_blocks DROP COLUMN IF EXISTS tmp_geom_buffer;

-- index
CREATE INDEX aidx_neighborhood_census_blocks_road_ids
ON neighborhood_census_blocks USING gin (
    road_ids
);
ANALYZE neighborhood_census_blocks (road_ids);
