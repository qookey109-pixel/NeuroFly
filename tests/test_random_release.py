import json

import pytest

from neurofly.curriculum import CurriculumMazeEnvironment, RANDOM_CURRICULUM_VERSION
from neurofly.random_release import migrate_training_copy


def test_stage_two_migration_keeps_source_brain_and_resets_only_stage_credit(tmp_path):
    source, dest = tmp_path / "fixed", tmp_path / "trial"
    source.mkdir()
    env = CurriculumMazeEnvironment(seed=17)
    env.curriculum_stage = 2
    env.reset()
    env.stage_clear_counts["2"] = 1
    env.total_ticks = 990
    state = env.persistence_snapshot()
    (source / "brain.npz").write_bytes(b"brain")
    (source / "brain.decoder.json").write_bytes(b"decoder")
    (source / "brain.maze.json").write_text(json.dumps(state))
    target = migrate_training_copy(source, dest)
    assert target.read_bytes() == b"brain"
    m = json.loads(target.with_suffix(".maze.json").read_text())
    assert m["curriculum_version"] == RANDOM_CURRICULUM_VERSION
    assert m["curriculum_stage"] == 2 and m["stage_clear_counts"]["2"] == 0
    assert m["total_ticks"] == 990 and m["episode"] == state["episode"] + 1
    assert m["grid"] != state["grid"] and m["advance_on_reset"] is False
    assert json.loads((source / "brain.maze.json").read_text()) == state
    restarted = CurriculumMazeEnvironment(random_maze=True)
    restarted.restore(m)
    assert restarted.persistence_snapshot()["grid"] == m["grid"]
    with pytest.raises(FileExistsError):
        migrate_training_copy(source, dest)
