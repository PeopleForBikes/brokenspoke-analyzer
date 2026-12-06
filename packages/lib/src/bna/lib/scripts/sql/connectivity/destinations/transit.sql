----------------------------------------
-- INPUTS
-- location: neighborhood
-- proj: :nb_output_srid psql var must be set before running this script,
--       e.g. psql -v nb_output_srid=2163 cluster_tolerance=75 -f transit.sql
----------------------------------------
DROP TABLE IF EXISTS generated.neighborhood_transit;

CREATE TABLE generated.neighborhood_transit (
    id SERIAL PRIMARY KEY,
    blockid20 CHARACTER VARYING(15)[],
    osm_id BIGINT,
    transit_name TEXT,
    pop_low_stress INT,
    pop_high_stress INT,
    pop_score FLOAT,
    geom_pt GEOMETRY (POINT, :nb_output_srid),
    geom_poly GEOMETRY (POLYGON, :nb_output_srid)
);

-- insert points from polygons
-- The rows are inserted in osm_id order, so that each one always gets the
-- same id.
INSERT INTO generated.neighborhood_transit (
    osm_id, transit_name, geom_pt, geom_poly
)
SELECT
    osm_id,
    name,
    ST_Centroid(way), -- noqa: AL03
    way
FROM neighborhood_osm_full_polygon
WHERE
    amenity IN ('bus_station', 'ferry_terminal')
    OR (railway = 'station' AND (station IS NULL OR station != 'miniature'))
    OR (
        public_transport = 'station'
        AND NOT (railway = 'station' AND station = 'miniature')
    )
ORDER BY osm_id, way;

-- remove subareas
DELETE FROM generated.neighborhood_transit
WHERE EXISTS (
    SELECT 1
    FROM generated.neighborhood_transit AS s
    WHERE
        ST_Contains(s.geom_poly, neighborhood_transit.geom_poly)
        AND s.id != generated.neighborhood_transit.id
);

-- index
CREATE INDEX sidx_neighborhood_transit_geomply
ON neighborhood_transit USING gist (
    geom_poly
);
ANALYZE generated.neighborhood_transit (geom_poly);

-- insert points
-- The geometries are clustered in osm_id order: the order of the clusters,
-- and so the id each one gets, follows the order of the input geometries,
-- which would otherwise be the physical order of the rows.
INSERT INTO generated.neighborhood_transit (
    geom_pt
)
SELECT
    ST_Centroid(
        ST_CollectionExtract(
            unnest(
                ST_ClusterWithin(way, :cluster_tolerance ORDER BY osm_id, way)
            ),
            1
        )
    )
FROM neighborhood_osm_full_point
WHERE (
    amenity IN ('bus_station', 'ferry_terminal')
    OR (
        railway = 'station'
        AND (station IS NULL OR station != 'miniature')
    )
    OR (
        public_transport = 'station'
        AND NOT (railway = 'station' AND station = 'miniature')
    )
)
AND NOT EXISTS (
    SELECT 1
    FROM neighborhood_transit AS s
    WHERE
        ST_DWithin(
            s.geom_poly, neighborhood_osm_full_point.way, :cluster_tolerance
        )
);

-- index
CREATE INDEX sidx_neighborhood_transit_geompt
ON neighborhood_transit USING gist (
    geom_pt
);
ANALYZE generated.neighborhood_transit (geom_pt);

-- set blockid20
UPDATE generated.neighborhood_transit
SET blockid20 = array((
    SELECT cb.geoid20
    FROM neighborhood_census_blocks AS cb
    WHERE
        ST_Intersects(neighborhood_transit.geom_poly, cb.geom)
        OR ST_Intersects(neighborhood_transit.geom_pt, cb.geom)
    ORDER BY cb.geoid20
));

-- block index
CREATE INDEX IF NOT EXISTS aidx_neighborhood_transit_blockid20
ON neighborhood_transit USING gin (
    blockid20
);
ANALYZE generated.neighborhood_transit (blockid20);
