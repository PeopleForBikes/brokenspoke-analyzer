----------------------------------------
-- INPUTS
-- location: neighborhood
----------------------------------------
UPDATE neighborhood_ways SET one_way_car = NULL;

-- ft direction
-- The tags are compared trimmed and lower-cased, so Yes and Circular match too.
-- A roundabout or a circular junction without a oneway tag is one-way in the
-- direction it is drawn, as osm2pgrouting also assumes. Any oneway tag it has
-- is followed instead.
UPDATE neighborhood_ways
SET one_way_car = 'ft'
FROM neighborhood_osm_full_line AS osm
WHERE
    neighborhood_ways.osm_id = osm.osm_id
    AND (
        lower(trim(osm.oneway)) IN ('1', 'yes', 'true')
        OR (
            lower(trim(osm.junction)) IN ('roundabout', 'circular')
            AND coalesce(trim(osm.oneway), '') = ''
        )
    );

-- tf direction
UPDATE neighborhood_ways
SET one_way_car = 'tf'
FROM neighborhood_osm_full_line AS osm
WHERE
    neighborhood_ways.osm_id = osm.osm_id
    AND trim(osm.oneway) = '-1';
