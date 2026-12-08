----------------------------------------
-- INPUTS
-- location: neighborhood
-- proj: :nb_output_srid psql var must be set before running this script,
--       e.g. psql -v nb_output_srid=2163 -f schools.sql
----------------------------------------
DROP TABLE IF EXISTS generated.neighborhood_schools;

CREATE TABLE generated.neighborhood_schools (
    id SERIAL PRIMARY KEY,
    blockid20 CHARACTER VARYING(15)[],
    osm_id BIGINT,
    school_name TEXT,
    pop_low_stress INT,
    pop_high_stress INT,
    pop_score FLOAT,
    geom_pt GEOMETRY (POINT, :nb_output_srid),
    geom_poly GEOMETRY (POLYGON, :nb_output_srid)
);

-- insert points from polygons
-- The rows are inserted in osm_id order, so that each one always gets the
-- same id.
INSERT INTO generated.neighborhood_schools (
    osm_id, school_name, geom_pt, geom_poly
)
SELECT
    osm_id,
    name,
    ST_Centroid(way),  -- noqa: AL03
    way
FROM neighborhood_osm_full_polygon
WHERE amenity IN ('school', 'kindergarten')
ORDER BY osm_id, way;

-- remove subareas that are mistakenly designated as amenity=school
DELETE FROM generated.neighborhood_schools
WHERE EXISTS (
    SELECT 1
    FROM generated.neighborhood_schools AS s
    WHERE
        ST_Contains(s.geom_poly, neighborhood_schools.geom_poly)
        AND s.id != generated.neighborhood_schools.id
);

-- index
CREATE INDEX sidx_neighborhood_schools_geomply
ON neighborhood_schools USING gist (
    geom_poly
);
ANALYZE generated.neighborhood_schools (geom_poly);

-- insert points
-- The rows are inserted in osm_id order, so that each one always gets the
-- same id.
INSERT INTO generated.neighborhood_schools (
    osm_id, school_name, geom_pt
)
SELECT
    osm_id,
    name,
    way
FROM neighborhood_osm_full_point
WHERE
    amenity IN ('school', 'kindergarten')
    AND NOT EXISTS (
        SELECT 1
        FROM neighborhood_schools AS s
        WHERE ST_Intersects(s.geom_poly, neighborhood_osm_full_point.way)
    )
ORDER BY osm_id, way;

-- index
CREATE INDEX sidx_neighborhood_schools_geompt
ON neighborhood_schools USING gist (
    geom_pt
);
ANALYZE generated.neighborhood_schools (geom_pt);

-- set blockid20
UPDATE generated.neighborhood_schools
SET blockid20 = array((
    SELECT cb.geoid20
    FROM neighborhood_census_blocks AS cb
    WHERE
        ST_Intersects(neighborhood_schools.geom_poly, cb.geom)
        OR ST_Intersects(neighborhood_schools.geom_pt, cb.geom)
    ORDER BY cb.geoid20
));

-- block index
CREATE INDEX IF NOT EXISTS aidx_neighborhood_schools_blockid20
ON neighborhood_schools USING gin (
    blockid20
);
ANALYZE generated.neighborhood_schools (blockid20);
