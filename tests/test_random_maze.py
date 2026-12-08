from collections import deque

import pytest

from neurofly.curriculum import CurriculumMazeEnvironment
from neurofly.training import build_parser


def walls(env):
    return tuple(tuple(c == "#" for c in row) for row in env.grid)


def test_each_randomized_episode_is_connected_and_has_safe_spawns():
    env = CurriculumMazeEnvironment(seed=109, random_maze=True)
    env.curriculum_stage = 4
    previous = walls(env)
    flies, enemies = set(), set()
    food_count = CurriculumMazeEnvironment(seed=109).food_left()
    for _ in range(50):
        env.reset("captured")
        assert walls(env) != previous
        previous = walls(env)
        fly = (env.fly["x"], env.fly["y"])
        flies.add(fly)
        spawns = {(enemy["x"], enemy["y"]) for enemy in env.enemies}
        enemies.update(spawns)
        assert len(spawns) == 2
        assert all(abs(x-fly[0]) + abs(y-fly[1]) >= 6 for x, y in spawns)
        assert env.food_left() == food_count
        seen = {fly}
        queue = deque([fly])
        while queue:
            for _, x, y in env.neighbors(*queue.popleft()):
                if (x, y) not in seen:
                    seen.add((x, y))
                    queue.append((x, y))
        assert seen == {(x, y) for y, row in enumerate(env.grid) for x, c in enumerate(row) if c != "#"}
        assert spawns <= seen
    assert len(flies) > 20
    assert len(enemies) > 20


def test_seed_and_checkpoint_replay_without_mixing_campaigns():
    a = CurriculumMazeEnvironment(seed=109, random_maze=True)
    b = CurriculumMazeEnvironment(seed=109, random_maze=True)
    assert walls(a) == walls(b)
    a.curriculum_stage = 2
    a.reset("manual")
    payload = a.persistence_snapshot()
    with pytest.raises(ValueError, match="checkpoint"):
        CurriculumMazeEnvironment().restore(payload)
    with pytest.raises(ValueError, match="checkpoint"):
        b.restore(CurriculumMazeEnvironment().persistence_snapshot())
    b.restore(payload)
    assert walls(a) == walls(b) and a.fly == b.fly and a.enemies == b.enemies
    next_layout = walls(a)
    a.reset("captured")
    b.reset("captured")
    assert walls(a) == walls(b) != next_layout
    assert a.fly == b.fly and a.enemies == b.enemies


def test_random_mode_is_explicit():
    args = build_parser().parse_args(["--random-maze"])
    assert args.random_maze


def test_random_mode_refuses_standard_paths_before_accessing_runtime():
    from neurofly.training import run_self_training

    with pytest.raises(ValueError, match="isolated"):
        run_self_training(random_maze=True)
