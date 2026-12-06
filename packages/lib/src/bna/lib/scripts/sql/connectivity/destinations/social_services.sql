----------------------------------------
-- INPUTS
-- location: neighborhood
-- proj: :nb_output_srid psql var must be set before running this script,
--       e.g. psql -v nb_output_srid=2163 -f social_services.sql
----------------------------------------
DROP TABLE IF EXISTS generated.neighborhood_social_services;

CREATE TABLE generated.neighborhood_social_services (
    id SERIAL PRIMARY KEY,
    blockid20 CHARACTER VARYING(15)[],
    osm_id BIGINT,
    service_name TEXT,
    pop_low_stress INT,
    pop_high_stress INT,
    pop_score FLOAT,
    geom_pt GEOMETRY (POINT, :nb_output_srid),
    geom_poly GEOMETRY (POLYGON, :nb_output_srid)
);

-- insert points from polygons
-- The rows are inserted in osm_id order, so that each one always gets the
-- same id.
INSERT INTO generated.neighborhood_social_services (
    osm_id, service_name, geom_pt, geom_poly
)
SELECT
    osm_id,
    name,
    ST_Centroid(way),  -- noqa: AL03
    way
FROM neighborhood_osm_full_polygon
WHERE amenity = 'social_facility'
ORDER BY osm_id, way;

-- remove subareas that are already covered
DELETE FROM generated.neighborhood_social_services
WHERE EXISTS (
    SELECT 1
    FROM generated.neighborhood_social_services AS s
    WHERE
        ST_Contains(s.geom_poly, neighborhood_social_services.geom_poly)
        AND s.id != generated.neighborhood_social_services.id
);

-- index
CREATE INDEX sidx_neighborhood_social_services_geomply
ON neighborhood_social_services USING gist (
    geom_poly
);
ANALYZE neighborhood_social_services (geom_poly);

-- insert points
-- The rows are inserted in osm_id order, so that each one always gets the
-- same id.
INSERT INTO generated.neighborhood_social_services (
    osm_id, service_name, geom_pt
)
SELECT
    osm_id,
    name,
    way
FROM neighborhood_osm_full_point
WHERE
    amenity = 'social_facility'
    AND NOT EXISTS (
        SELECT 1
        FROM neighborhood_social_services AS s
        WHERE ST_Intersects(s.geom_poly, neighborhood_osm_full_point.way)
    )
ORDER BY osm_id, way;

-- index
CREATE INDEX sidx_neighborhood_social_services_geompt
ON neighborhood_social_services USING gist (
    geom_pt
);
ANALYZE generated.neighborhood_social_services (geom_pt);

-- set blockid20
UPDATE generated.neighborhood_social_services
SET blockid20 = array((
    SELECT cb.geoid20
    FROM neighborhood_census_blocks AS cb
    WHERE
        ST_Intersects(neighborhood_social_services.geom_poly, cb.geom)
        OR ST_Intersects(neighborhood_social_services.geom_pt, cb.geom)
    ORDER BY cb.geoid20
));

-- block index
CREATE INDEX IF NOT EXISTS aidx_neighborhood_social_services_blockid20
ON neighborhood_social_services USING gin (
    blockid20
);
ANALYZE generated.neighborhood_social_services (blockid20);
