import json
from pathlib import Path

import pytest

from neurofly import curriculum, food_odor_ab, training


@pytest.mark.parametrize("left,right", [(0.65, 0.25), (0.25, 0.65), (0.55, 0.55), (0.98, 0.28), (0.02, 0.01)])
def test_only_food_lateral_contrast_changes(left, right):
    base = {"food": {"left": left, "right": right, "front": .4, "back": .2,
                     "intensity": (left + right) / 2}, "danger": {"left": .45, "right": .7}}
    new = food_odor_ab.sharpen_food_lateral(base)
    a, b = new["food"]["left"], new["food"]["right"]
    assert 0 <= a <= 1 and 0 <= b <= 1
    assert a + b == pytest.approx(left + right)
    assert (a > b, a < b) == (left > right, left < right)
    assert new["food"]["front"] == .4 and new["food"]["back"] == .2
    assert new["food"]["intensity"] == base["food"]["intensity"]
    assert new["danger"] == base["danger"]
    assert base["food"]["left"] == left and base["food"]["right"] == right
    if left == right or (left + right) / 2 < .2:
        assert (a, b) == (left, right)
    else:
        assert abs(a-b) > abs(left-right)


@pytest.mark.parametrize("random_maze",[False, True])
def test_two_arms_share_frozen_world_and_do_not_publish(tmp_path, monkeypatch, random_maze):
    source = tmp_path / "source"
    source.mkdir()
    prefix = "random-maze-brain" if random_maze else "brain"
    version = curriculum.RANDOM_CURRICULUM_VERSION if random_maze else curriculum.CURRICULUM_VERSION
    world = {"curriculum_stage": 2, "curriculum_version": version, "total_food": 30, "total_deaths": 3,
             "total_world_ticks": 40, "total_clears": 2, "_rng_state": "fixture"}
    for name in [prefix + suffix for suffix in (".npz",".maze.json",".decoder.json")]:
        (source / name).write_text(json.dumps(world) if name.endswith(".maze.json") else name)
    before = {p.name: p.read_bytes() for p in source.iterdir()}
    calls = []
    original = curriculum.virtual_olfaction

    def train(*, checkpoint, steps, **kw):
        assert Path(checkpoint).parent != source
        assert Path(checkpoint).stem == prefix and kw["random_maze"] is random_maze
        assert json.loads(Path(checkpoint).with_suffix(".maze.json").read_text()) == world
        assert training.GitHubOIDCLivePublisher.from_environment() is None
        signal = {"food": {"left": .7, "right": .3}, "danger": {"left": .4}}
        test_odor = curriculum.virtual_olfaction()
        assert test_odor["danger"] == signal["danger"]
        calls.append(test_odor["food"]["left"])
        adjusted = len(calls) == 2
        out = dict(world, total_food=33 if adjusted else 31, total_world_ticks=47 if adjusted else 46)
        Path(checkpoint).with_suffix(".maze.json").write_text(json.dumps(out))
        return {"steps": steps, "live_published": 0, "observations": [
            {"decision_applied": True, "action_overridden": False} for _ in range(steps)
        ], "receipt_sha256": str(len(calls))}

    monkeypatch.setattr(curriculum, "virtual_olfaction", lambda **_: {
        "food": {"left": .7, "right": .3}, "danger": {"left": .4}})
    monkeypatch.setattr(training, "run_self_training", train)
    result = food_odor_ab.run_probe(source, tmp_path / "ab", steps=10, random_maze=random_maze)
    assert calls[0] == .7 and calls[1] > .7
    assert result["arms"]["contrast"]["food_per_1000_applied_decisions"] == 300
    assert result["assessment"] == "EXPOSURE_MISMATCH"
    assert result["improvement_verified"] is False
    assert {p.name: p.read_bytes() for p in source.iterdir()} == before
    assert curriculum.virtual_olfaction()["food"]["left"] == .7


def test_saturated_food_signal_cannot_claim_an_increase():
    odor = {"food": {"left": 1.0, "right": 0.2}}
    assert food_odor_ab.sharpen_food_lateral(odor) is odor
