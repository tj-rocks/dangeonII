import sys, hashlib
sys.path.insert(0, ".")
from game.system.gameplay.dungeon.generation import DungeonGenerator, DescentDungeonGenerator, StairPlacementError
base = dict(width=60, height=50, section_count=5, section_sizes=[[7,7],[9,7],[9,9]], section_elevations=[1,2,3,4],
            adjacent_probability=0.4, corridor_elevation=1, wall_thickness=2, corridor_width=3, max_attempts=2000,
            stair_attempts=30, layout_attempts=40, stair_sides=["east","south"], stair_landing_length=1,
            cliff_sides=["east","south"], stair_clearance=2, level_stair=dict(enabled=True, visible_treads=2, direction="south"))
out = []
for seed in range(40):
    try:
        g = DungeonGenerator(**base, seed=seed)
        d = g.generate()
        h = hashlib.md5(repr((d.terrain, d.elevations, [[None if s is None else (s.base_height, s.up_direction) for s in r] for r in d.stair_blocks], g.rooms, g.random.random())).encode()).hexdigest()
    except StairPlacementError:
        h = "ERR"
    out.append(h)
for seed in range(10):
    try:
        g = DescentDungeonGenerator(60, 60, 8, 2, 8, dict(min_map_size=20, max_map_size=100, min_elevation=2, max_elevation=20),
                                    [0.6, 0.8], 3, 1, ["east", "south", "corner"], 1, 50,
                                    dict(enabled=True, direction="south", visible_treads=2), seed)
        d = g.generate()
        h = hashlib.md5(repr((d.terrain, d.elevations, g.rooms, g.random.random())).encode()).hexdigest()
    except Exception as e:
        h = "ERR" + type(e).__name__
    out.append(h)
print(hashlib.md5("".join(out).encode()).hexdigest(), sum(o.startswith("ERR") for o in out), len(out))
