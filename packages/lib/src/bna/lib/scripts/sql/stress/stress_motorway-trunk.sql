----------------------------------------
-- Stress ratings for:
--      motorway
--      motorway_link
--      trunk
--      trunk_link
-- INPUTS
-- location: neighborhood
----------------------------------------
UPDATE neighborhood_ways SET
    ft_seg_stress = CASE
        WHEN ft_bike_infra = 'track' THEN 1
        ELSE 3
    END,
    tf_seg_stress = CASE
        WHEN tf_bike_infra = 'track' THEN 1
        ELSE 3
    END
WHERE functional_class IN ('motorway', 'motorway_link', 'trunk', 'trunk_link');
