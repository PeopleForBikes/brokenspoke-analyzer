----------------------------------------
-- INPUTS
-- location: neighborhood
-- proj: :nb_output_srid psql var must be set before running this script,
-- :cluster_tolerance psql var must be set before running this script.
--       e.g. psql -v nb_output_srid=2163 -v cluster_tolerance=50 -f community_centers.sql
----------------------------------------
DROP TABLE IF EXISTS generated.neighborhood_community_centers;

CREATE TABLE generated.neighborhood_community_centers (
    id SERIAL PRIMARY KEY,
    blockid20 CHARACTER VARYING(15)[],
    osm_id BIGINT,
    center_name TEXT,
    pop_low_stress INT,
    pop_high_stress INT,
    pop_score FLOAT,
    geom_pt GEOMETRY (POINT, :nb_output_srid),
    geom_poly GEOMETRY (MULTIPOLYGON, :nb_output_srid)
);

-- insert polygons
-- The geometries are clustered in osm_id order: the order of the clusters,
-- and so the id each one gets, follows the order of the input geometries,
-- which would otherwise be the physical order of the rows.
INSERT INTO generated.neighborhood_community_centers (
    geom_poly
)
SELECT
    ST_Multi(
        ST_Buffer(
            ST_CollectionExtract(
                unnest(
                    ST_ClusterWithin(
                        way, :cluster_tolerance ORDER BY osm_id, way
                    )
                ),
                3
            ),
            0
        )
    )
FROM neighborhood_osm_full_polygon
WHERE amenity IN ('community_centre', 'community_center');

-- set points on polygons
UPDATE generated.neighborhood_community_centers
SET geom_pt = ST_Centroid(geom_poly);

-- index
CREATE INDEX sidx_neighborhood_community_centers_geomply
ON neighborhood_community_centers USING gist (
    geom_poly
);
ANALYZE neighborhood_community_centers (geom_poly);

-- insert points
-- The rows are inserted in osm_id order, so that each one always gets the
-- same id.
INSERT INTO generated.neighborhood_community_centers (
    osm_id, center_name, geom_pt
)
SELECT
    osm_id,
    name,
    way
FROM neighborhood_osm_full_point
WHERE
    amenity IN ('community_centre', 'community_center')
    AND NOT EXISTS (
        SELECT 1
        FROM neighborhood_community_centers AS s
        WHERE ST_Intersects(s.geom_poly, neighborhood_osm_full_point.way)
    )
ORDER BY osm_id, way;

-- index
CREATE INDEX sidx_neighborhood_community_centers_geompt
ON neighborhood_community_centers USING gist (
    geom_pt
);
ANALYZE generated.neighborhood_community_centers (geom_pt);

-- set blockid20
UPDATE generated.neighborhood_community_centers
SET blockid20 = array((
    SELECT cb.geoid20
    FROM neighborhood_census_blocks AS cb
    WHERE
        ST_Intersects(neighborhood_community_centers.geom_poly, cb.geom)
        OR ST_Intersects(neighborhood_community_centers.geom_pt, cb.geom)
    ORDER BY cb.geoid20
));

-- block index
CREATE INDEX IF NOT EXISTS aidx_neighborhood_community_centers_blockid20
ON neighborhood_community_centers USING gin (
    blockid20
);
ANALYZE generated.neighborhood_community_centers (blockid20);
