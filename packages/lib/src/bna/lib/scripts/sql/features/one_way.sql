----------------------------------------
-- INPUTS
-- location: neighborhood
----------------------------------------
UPDATE neighborhood_ways SET one_way_car = NULL;

-- ft direction
-- A roundabout is one-way in the direction it is drawn, unless tagged
-- otherwise, as osm2pgrouting also assumes.
UPDATE neighborhood_ways
SET one_way_car = 'ft'
FROM neighborhood_osm_full_line AS osm
WHERE
    neighborhood_ways.osm_id = osm.osm_id
    AND (
        trim(osm.oneway) IN ('1', 'yes')
        OR (
            trim(osm.junction) = 'roundabout'
            AND coalesce(trim(osm.oneway), '') NOT IN ('no', '-1')
        )
    );

-- tf direction
UPDATE neighborhood_ways
SET one_way_car = 'tf'
FROM neighborhood_osm_full_line AS osm
WHERE
    neighborhood_ways.osm_id = osm.osm_id
    AND trim(osm.oneway) = '-1';
