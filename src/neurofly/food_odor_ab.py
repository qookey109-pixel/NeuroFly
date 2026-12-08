"""Isolated comparison of left/right food-scent contrast in NeuroFly Stage 2."""

from __future__ import annotations

import argparse
import hashlib
import json
import shutil
from pathlib import Path
from typing import Any
from unittest.mock import patch

from . import curriculum, training

CHECKPOINT_FILES = ("brain.npz", "brain.maze.json", "brain.decoder.json")
MIN_INTENSITY = 0.2
CONTRAST = 1.25


def sharpen_food_lateral(odor: dict[str, Any]) -> dict[str, Any]:
    """Improve contrast without changing the average or supplying a direction."""
    food = odor["food"]
    left, right = float(food["left"]), float(food["right"])
    mean = (left + right) / 2
    if mean < MIN_INTENSITY or left == right:
        return odor
    half_delta = (left - right) / 2
    limit = min(mean, 1 - mean)
    adjusted = max(-limit, min(limit, half_delta * CONTRAST))
    if abs(adjusted) <= abs(half_delta) + 1e-12:
        return odor
    return {**odor, "food": {**food, "left": mean + adjusted, "right": mean - adjusted}}


def _hashes(root: Path, files: tuple[str, ...] = CHECKPOINT_FILES) -> dict[str, str]:
    result = {}
    for name in files:
        path = root / name
        if path.is_symlink() or not path.is_file():
            raise ValueError(f"Expected a regular checkpoint component: {name}")
        with path.open("rb") as stream:
            result[name] = hashlib.file_digest(stream, "sha256").hexdigest()
    return result


def run_probe(source: Path, work: Path, *, steps: int = 600, random_maze: bool = False) -> dict[str, Any]:
    if not 1 <= steps <= 1200:
        raise ValueError("Projection limited to 1–1200 decisions per arm")
    source, work = source.resolve(), work.resolve()
    if source == work or source in work.parents or work in source.parents:
        raise ValueError("Work directory must be separate from the source checkpoint")
    root_name = "random-maze-brain" if random_maze else "brain"
    receipt_name = "random-maze-receipt.json" if random_maze else "training-receipt.json"
    files = tuple(root_name + ext for ext in (".npz", ".maze.json", ".decoder.json"))
    expected_version = curriculum.RANDOM_CURRICULUM_VERSION if random_maze else curriculum.CURRICULUM_VERSION
    before = _hashes(source, files)
    world = json.loads((source / files[1]).read_text())
    if world.get("curriculum_version") != expected_version:
        raise ValueError("Checkpoint curriculum does not match selected probe mode")
    if world.get("curriculum_stage") != 2 or world.get("direct_action_override_enabled", False):
        raise ValueError("Expected an autonomous Stage 2 checkpoint")
    if not isinstance(world.get("_rng_state"), str):
        raise ValueError("Source checkpoint has no reproducible world RNG state")
    work.mkdir(parents=True, exist_ok=False)
    arms = {}
    original_odor = curriculum.virtual_olfaction
    for name in ("baseline", "contrast"):
        arm = work / name
        arm.mkdir()
        for file_name in files:
            shutil.copyfile(source / file_name, arm / file_name)
        if _hashes(arm, files) != before:
            raise RuntimeError("Arm checkpoint does not match the frozen source")

        strengthened = 0

        def _signal(**kwargs: Any) -> dict[str, Any]:
            nonlocal strengthened
            odor = original_odor(**kwargs)
            updated = sharpen_food_lateral(odor) if name == "contrast" else odor
            strengthened += updated is not odor
            return updated

        # Scoped to this diagnostic process only. No live stream or website writes.
        with (
            patch.object(curriculum, "virtual_olfaction", _signal),
            patch.object(training.GitHubOIDCLivePublisher, "from_environment", return_value=None),
        ):
            receipt = training.run_self_training(
                steps=steps, checkpoint=arm / files[0],
                receipt=arm / receipt_name,
                seed=109, playback_steps=min(240, steps), curriculum=True, random_maze=random_maze,
            )

        observations = receipt["observations"]
        if (
            receipt["steps"] != steps or len(observations) != steps
            or receipt["live_published"] != 0
            or any(row.get("action_overridden") is not False for row in observations)
        ):
            raise RuntimeError("Probe violated its decision or isolation contract")
        if _hashes(source, files) != before:
            raise RuntimeError("Source checkpoint changed during comparison")

        final = json.loads((arm / files[1]).read_text())
        if final.get("curriculum_version") != expected_version:
            raise RuntimeError("Arm changed curriculum version")
        applied = sum(row.get("decision_applied") is True for row in observations)
        if applied == 0:
            raise RuntimeError("Arm applied no neural decisions")
        output = {"applied_decisions": applied, "strengthened_samples": strengthened,
                  "end_stage": final["curriculum_stage"], "receipt_sha256": receipt["receipt_sha256"]}
        for counter in ("total_food", "total_deaths", "total_world_ticks", "total_clears"):
            delta = int(final[counter]) - int(world[counter])
            if delta < 0:
                raise RuntimeError(f"Counter went backwards: {counter}")
            output[counter + "_delta"] = delta
        output["food_per_1000_applied_decisions"] = round(1000 * output["total_food_delta"] / applied, 3)
        output["deaths_per_1000_applied_decisions"] = round(1000 * output["total_deaths_delta"] / applied, 3)
        arms[name] = output

    a, b = arms["baseline"], arms["contrast"]
    exposure = ("applied_decisions", "total_world_ticks_delta", "end_stage")
    if any(a[key] != b[key] for key in exposure):
        assessment = "EXPOSURE_MISMATCH"
    elif not b["strengthened_samples"]:
        assessment = "CONTRAST_NOT_EXERCISED"
    elif b["total_food_delta"] > a["total_food_delta"] and b["total_deaths_delta"] <= a["total_deaths_delta"]:
        assessment = "EXPLORATORY_SIGNAL_ONLY"
    else:
        assessment = "NO_EXPLORATORY_GAIN"
    report = {"schema": "neurofly-food-lateral-ab-v1", "source_checkpoint_sha256": before,
              "curriculum_version": expected_version, "steps_per_arm": steps, "arms": arms, "assessment": assessment,
              "improvement_verified": False}
    (work / "report.json").write_text(json.dumps(report, indent=2, sort_keys=True) + "\n")
    return report


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source-dir", type=Path, required=True)
    parser.add_argument("--work-dir", type=Path, required=True)
    parser.add_argument("--steps", type=int, default=600)
    parser.add_argument("--random-maze", action="store_true")
    args = parser.parse_args()
    print(json.dumps(run_probe(args.source_dir, args.work_dir, steps=args.steps, random_maze=args.random_maze), indent=2))


if __name__ == "__main__":
    main()
