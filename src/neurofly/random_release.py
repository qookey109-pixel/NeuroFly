"""Create an isolated random-maze pilot from a copy of a fixed-map checkpoint."""
from __future__ import annotations

import argparse
import json
import shutil
from pathlib import Path

from .curriculum import CURRICULUM_VERSION, RANDOM_CURRICULUM_VERSION, CurriculumMazeEnvironment


def migrate_training_copy(source: Path, workspace: Path) -> Path:
    source, workspace = source.resolve(), workspace.resolve()
    if workspace == source or source in workspace.parents or workspace in source.parents:
        raise ValueError("Pilot must have a separate work directory")
    checkpoint_files = [source / name for name in ("brain.npz", "brain.maze.json", "brain.decoder.json")]
    if any(p.is_symlink() or not p.is_file() for p in checkpoint_files):
        raise ValueError("Pilot requires a complete, regular fixed-maze checkpoint")
    old_state = json.loads(checkpoint_files[1].read_text())
    if old_state.get("curriculum_version") != CURRICULUM_VERSION:
        raise ValueError("Pilot must start from a known fixed-maze curriculum")
    if not isinstance(old_state.get("_rng_state"), str):
        raise ValueError("Source checkpoint has no world RNG state")
    fixed = CurriculumMazeEnvironment()
    fixed.restore(old_state)
    new = CurriculumMazeEnvironment(random_maze=True)
    # Restore validated state into memory, then discard its old maze before any
    # decision. The fixed checkpoint and historical clear records stay intact.
    state = fixed.persistence_snapshot()
    state.update(curriculum_version=RANDOM_CURRICULUM_VERSION,
                 stage_clear_counts={}, stage_history=[], advance_on_reset=False)
    new.restore(state)
    new.reset("random_maze_pilot_start")
    workspace.mkdir(parents=True, exist_ok=False)
    checkpoint = workspace / "random-maze-brain.npz"
    shutil.copyfile(checkpoint_files[0], checkpoint)
    shutil.copyfile(checkpoint_files[2], checkpoint.with_suffix(".decoder.json"))
    checkpoint.with_suffix(".maze.json").write_text(json.dumps(new.persistence_snapshot()) + "\n")
    return checkpoint


def verify_episode_layouts(states: list[dict], *, require_transition: bool = False) -> int:
    """Validate layout continuity without mistaking eaten pellets for wall changes."""
    previous_episode = None
    previous_walls = None
    count = 0
    for state in states:
        if state.get("curriculum_version") != RANDOM_CURRICULUM_VERSION:
            raise ValueError("Random trajectory contained a different curriculum version")
        episode, grid = state.get("episode"), state.get("grid")
        if not isinstance(episode, int) or episode <= 0:
            raise ValueError("Random trajectory lacks an episode number")
        if not isinstance(grid, list) or len(grid) != 14 or any(
            not isinstance(row, str) or len(row) != 19 or set(row) - set("#.o ")
            for row in grid
        ):
            raise ValueError("Random trajectory lacks a valid maze grid")
        walls = tuple(tuple(cell == "#" for cell in row) for row in grid)
        if episode == previous_episode:
            if walls != previous_walls:
                raise ValueError("Maze changed inside an episode")
        else:
            if previous_episode is not None and episode < previous_episode:
                raise ValueError("Random trajectory episode went backwards")
            if walls == previous_walls:
                raise ValueError("Random maze repeated in adjacent recorded episodes")
            count += 1
        previous_episode, previous_walls = episode, walls
    if not count or (require_transition and count < 2):
        raise ValueError("Initial publication needs evidence across an episode boundary: need two episodes")
    return count


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source-dir", required=True, type=Path)
    parser.add_argument("--pilot-dir", required=True, type=Path)
    args = parser.parse_args()
    print(migrate_training_copy(args.source_dir, args.pilot_dir))

if __name__ == "__main__":
    main()
