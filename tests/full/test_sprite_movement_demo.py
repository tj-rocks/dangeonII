"""Independent sprite demo movement checks; no game integration."""
import math
import pytest
from system.configuration import load_settings
from system.pixellab.movement_demo import move, project, DIRECTION_BY_VECTOR


def test_all_eight_directions_have_equal_screen_speed():
    config = load_settings('pixellab_demo.yml')
    start = (3,3)
    a = project(start,config)
    for vector in DIRECTION_BY_VECTOR:
        b = project(move(start,vector,0.1,config),config)
        assert math.dist(a,b) == pytest.approx(config['speed_pixels_per_second']*0.1)
        assert (b[0]-a[0])*vector[0] >= 0
        assert (b[1]-a[1])*vector[1] >= 0
    assert move(start,(0,0),1,config) == start


def test_demo_feet_stay_inside_floor():
    config = load_settings('pixellab_demo.yml')
    for vector in DIRECTION_BY_VECTOR:
        x,y=move((3,3),vector,100,config)
        assert 0 <= x <= config['map_size'][0]-1
        assert 0 <= y <= config['map_size'][1]-1
