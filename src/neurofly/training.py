from __future__ import annotations

import argparse
import json
import platform
import queue
import threading
import time
from collections import deque
from pathlib import Path
from typing import Any

from .brain_runtime import MaleCNSBrain
from .curriculum import RANDOM_CURRICULUM_VERSION, CurriculumMazeEnvironment
from .goal_training import GoalMazeSession
from .live_relay import GitHubOIDCLivePublisher
from .olfaction import OLFACTION_MODEL
from .preflight import collect_preflight
from .smoke import _digest_json, _neural_decision_verified, _public_maze_state
from .upstream import STONKFLY_COMMIT


GOAL_FIELDS = (
    "goal",
    "total_ticks",
    "world_ticks",
    "total_world_ticks",
    "total_active_seconds",
    "world_tick_seconds",
    "state_kind",
    "decision_action",
    "decision_applied",
    "action_autonomy_policy",
    "direct_action_override_enabled",
    "stall_stimulus_policy",
    "stall_stimulus_after",
    "stall_stimulus_interval",
    "stall_stimulus_frequency_hz",
    "stall_stimulus_pulses_per_decision",
    "anti_stall_policy",
    "anti_stall_stationary_steps",
    "anti_stall_force_forward_next",
    "raw_brain_action",
    "applied_action",
    "action_overridden",
    "override_reason",
    "clear_history",
    "first_clear_seconds",
    "latest_clear_seconds",
    "best_clear_seconds",
    "first_clear_ticks",
    "latest_clear_ticks",
    "best_clear_ticks",
    "curriculum_version",
    "curriculum_stage",
    "curriculum_stage_name",
    "curriculum_stage_clears",
    "curriculum_clears_to_advance",
    "curriculum_enemy_count",
    "curriculum_world_tick_seconds",
    "curriculum_stage_history",
    "curriculum_complete",
    "olfaction",
    "enemy_navigation_policy",
    "enemy_pursuit_probability",
    "enemy_intercept_weight",
    "enemy_secondary_intercept_weight",
)

ODOR_TELEMETRY_FIELDS = (
    "olfaction_model",
    "olfaction",
    "food_odor_spikes",
    "danger_odor_spikes",
    "olfaction_report",
)

MOTOR_TELEMETRY_FIELDS = (
    "motor_decoder",
    "steering_type",
    "walking_drive_type",
    "forward_type",
    "left_hz",
    "right_hz",
    "difference_hz",
    "raw_difference_hz",
    "decoder_difference_hz",
    "steering_left_baseline_hz",
    "steering_right_baseline_hz",
    "steering_baseline_policy",
    "steering_baseline_alpha",
    "steering_observer_type",
    "steering_observer_left_hz",
    "steering_observer_right_hz",
    "steering_observer_difference_hz",
    "steering_observer_used_for_action",
    "walking_drive_hz",
    "walking_drive_left_hz",
    "walking_drive_right_hz",
    "walking_drive_spikes",
    "steering_threshold_hz",
    "forward_hz",
    "forward_left_hz",
    "forward_right_hz",
    "steering_spikes",
    "forward_spikes",
    "walking_spikes",
    "dnpe017_gate_used",
    "cell_ids",
    "external_reinforcement",
    "reinforcement_source",
    "reinforcement_pattern",
    "stimulus_ms",
    "stimulus_pulse_count",
    "stimulus_frequency_hz",
    "sensory_loop_policy",
    "sensory_loop_triggered",
    "sensory_loop_repeat_count",
    "sensory_loop_window",
    "sensory_loop_repeat_threshold",
    "sensory_loop_cooldown_remaining",
    "sensory_loop_direction_command",
    "frontal_wall_salience_policy",
    "frontal_wall_triggered",
    "frontal_wall_near",
    "frontal_wall_distance_cells",
    "frontal_wall_distance_threshold",
    "frontal_wall_pulses_per_decision",
    "frontal_wall_direction_command",
    "wall_rendering_policy",
    "retinal_left_luminance_mean",
    "retinal_right_luminance_mean",
    "retinal_luminance_asymmetry",
    "retinal_eye_left_luminance_mean",
    "retinal_eye_right_luminance_mean",
    "retinal_eye_luminance_asymmetry",
)


def _public_goal_state(state: dict[str, Any]) -> dict[str, Any]:
    public = _public_maze_state(state)
    for key in GOAL_FIELDS:
        if key in state:
            public[key] = state.get(key)

    source_telemetry = ((state.get("brain") or {}).get("telemetry") or {})
    public_telemetry = ((public.get("brain") or {}).get("telemetry") or {})
    for key in (*ODOR_TELEMETRY_FIELDS, *MOTOR_TELEMETRY_FIELDS):
        if key in source_telemetry:
            public_telemetry[key] = source_telemetry.get(key)
    return public


class LiveStatePump:
    """Publish visualization asynchronously so relay latency cannot slow science."""

    def __init__(self, publisher: GitHubOIDCLivePublisher | None, *, max_pending: int = 32) -> None:
        self.publisher = publisher
        self._queue: queue.Queue[tuple[int, dict[str, Any]]] = queue.Queue(maxsize=max_pending)
        self._stop = threading.Event()
        self._sequence = 0
        self._sequence_lock = threading.Lock()
        self._published = 0
        self._published_lock = threading.Lock()
        self._thread: threading.Thread | None = None
        if publisher is not None:
            self._thread = threading.Thread(
                target=self._worker,
                name="neurofly-live-publisher",
                daemon=True,
            )
            self._thread.start()

    @property
    def published(self) -> int:
        with self._published_lock:
            return self._published

    def submit(self, state: dict[str, Any]) -> bool:
        if self.publisher is None or not _neural_decision_verified(state):
            return False
        public = _public_goal_state(state)
        with self._sequence_lock:
            self._sequence += 1
            sequence = self._sequence
        item = (sequence, public)
        try:
            self._queue.put_nowait(item)
            return True
        except queue.Full:
            try:
                self._queue.get_nowait()
                self._queue.task_done()
            except queue.Empty:
                pass
            try:
                self._queue.put_nowait(item)
                return True
            except queue.Full:
                return False

    def _worker(self) -> None:
        assert self.publisher is not None
        while not self._stop.is_set() or not self._queue.empty():
            try:
                sequence, state = self._queue.get(timeout=0.2)
            except queue.Empty:
                continue
            try:
                if self.publisher.publish(state, sequence=sequence):
                    with self._published_lock:
                        self._published += 1
            finally:
                self._queue.task_done()

    def close(self, *, timeout: float = 3.0) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=timeout)


def run_self_training(
    *,
    steps: int = 1200,
    checkpoint: str | Path = "runs/free-malecns/brain.npz",
    receipt: str | Path = "runs/free-malecns/self-training-receipt.json",
    seed: int = 109,
    allow_low_memory: bool = False,
    playback_steps: int = 240,
    world_tick_seconds: float = 0.5,
    curriculum: bool = False,
    random_maze: bool = False,
    verified_random_live: bool = False,
) -> dict[str, Any]:
    if steps < 1:
        raise ValueError("steps must be >= 1")
    if playback_steps < 1:
        raise ValueError("playback_steps must be >= 1")
    if world_tick_seconds <= 0:
        raise ValueError("world_tick_seconds must be > 0")

    if verified_random_live and not random_maze:
        raise ValueError("Verified random relay requires random-maze mode")
    checkpoint, receipt = Path(checkpoint), Path(receipt)
    if random_maze:
        curriculum = True
        if checkpoint.name != "random-maze-brain.npz" or receipt.name != "random-maze-receipt.json":
            raise ValueError("Use isolated random-maze-brain.npz and random-maze-receipt.json paths")
        state_path = checkpoint.with_suffix(".maze.json")
        if checkpoint.exists() or state_path.exists():
            if not (checkpoint.is_file() and state_path.is_file()):
                raise ValueError("Random maze checkpoint requires both brain and maze state")
            if json.loads(state_path.read_text()).get("curriculum_version") != RANDOM_CURRICULUM_VERSION:
                raise ValueError("Random and fixed maze checkpoint versions must not be mixed")

    preflight = collect_preflight()
    if not preflight["ready"]:
        failed = [c["name"] for c in preflight["checks"] if c["required"] and not c["ok"]]
        raise RuntimeError("MaleCNS preflight failed: " + ", ".join(failed))
    if preflight["low_memory_guard"] and not allow_low_memory:
        raise RuntimeError(
            "Host memory is below the 12 GiB low-memory guard. "
            "Use a larger host or explicitly pass --allow-low-memory."
        )

    started = time.time()
    brain = MaleCNSBrain(checkpoint=checkpoint)
    environment = CurriculumMazeEnvironment(seed=seed, random_maze=random_maze) if curriculum else None
    session = GoalMazeSession(
        brain,
        checkpoint=checkpoint,
        seed=seed,
        world_tick_seconds=world_tick_seconds,
        environment=environment,
    )
    live = (
        GitHubOIDCLivePublisher.from_environment()
        if not random_maze or verified_random_live
        else None
    )
    pump = LiveStatePump(live)
    clears_before = session.environment.total_clears
    observations: list[dict[str, Any]] = []
    playback: deque[dict[str, Any]] = deque(maxlen=playback_steps)
    world_states_seen = 0

    def on_world_tick(state: dict[str, Any]) -> None:
        nonlocal world_states_seen
        world_states_seen += 1
        pump.submit(state)

    try:
        for index in range(1, steps + 1):
            state = session.tick(on_world_tick=on_world_tick)
            if not _neural_decision_verified(state):
                raise RuntimeError(
                    "MaleCNS returned a decision without verifiable neural activity; refusing to continue training"
                )

            telemetry = state["brain"]["telemetry"]
            public_state = _public_goal_state(state)
            odor = state.get("olfaction") or {}
            food_odor = odor.get("food") or {}
            danger_odor = odor.get("danger") or {}
            observations.append(
                {
                    "step": index,
                    "episode": state["episode"],
                    "action": state.get("decision_action") or state["last_action"],
                    "raw_brain_action": state.get("raw_brain_action") or state.get("decision_action"),
                    "applied_action": state.get("applied_action") or state["last_action"],
                    "action_overridden": state.get("action_overridden", False),
                    "override_reason": state.get("override_reason"),
                    "decision_applied": state.get("decision_applied", True),
                    "state_kind": state.get("state_kind", "neural_decision"),
                    "reward": state["last_reward"],
                    "event": state.get("step_event"),
                    "food_left": state["food_left"],
                    "total_clears": state.get("total_clears", 0),
                    "total_deaths": state.get("total_deaths", 0),
                    "world_ticks": state.get("world_ticks", 0),
                    "total_world_ticks": state.get("total_world_ticks", 0),
                    "total_active_seconds": state.get("total_active_seconds"),
                    "curriculum_stage": state.get("curriculum_stage"),
                    "curriculum_stage_name": state.get("curriculum_stage_name"),
                    "food_odor_left": food_odor.get("left"),
                    "food_odor_right": food_odor.get("right"),
                    "danger_odor_left": danger_odor.get("left"),
                    "danger_odor_right": danger_odor.get("right"),
                    "food_odor_spikes": telemetry.get("food_odor_spikes"),
                    "danger_odor_spikes": telemetry.get("danger_odor_spikes"),
                    "brain_ms": telemetry.get("brain_ms"),
                    "compute_seconds": telemetry.get("compute_seconds"),
                    "total_spikes": telemetry.get("total_spikes"),
                    "motor_decoder": telemetry.get("motor_decoder"),
                    "steering_type": telemetry.get("steering_type"),
                    "forward_type": telemetry.get("forward_type"),
                    "left_hz": telemetry.get("left_hz"),
                    "right_hz": telemetry.get("right_hz"),
                    "forward_hz": telemetry.get("forward_hz"),
                    "steering_spikes": telemetry.get("steering_spikes"),
                    "forward_spikes": telemetry.get("forward_spikes"),
                    "walking_spikes": telemetry.get("walking_spikes"),
                    "dnpe017_gate_used": telemetry.get("dnpe017_gate_used"),
                    "raw_difference_hz": telemetry.get("raw_difference_hz"),
                    "decoder_difference_hz": telemetry.get("decoder_difference_hz"),
                    "steering_left_baseline_hz": telemetry.get("steering_left_baseline_hz"),
                    "steering_right_baseline_hz": telemetry.get("steering_right_baseline_hz"),
                    "steering_observer_type": telemetry.get("steering_observer_type"),
                    "steering_observer_left_hz": telemetry.get("steering_observer_left_hz"),
                    "steering_observer_right_hz": telemetry.get("steering_observer_right_hz"),
                    "steering_observer_difference_hz": telemetry.get("steering_observer_difference_hz"),
                    "steering_observer_used_for_action": telemetry.get(
                        "steering_observer_used_for_action", False
                    ),
                    "sensory_loop_triggered": telemetry.get("sensory_loop_triggered", False),
                    "sensory_loop_repeat_count": telemetry.get("sensory_loop_repeat_count", 0),
                    "sensory_loop_cooldown_remaining": telemetry.get("sensory_loop_cooldown_remaining", 0),
                    "reinforcement": telemetry.get("reinforcement"),
                    "external_reinforcement": telemetry.get("external_reinforcement"),
                    "reinforcement_source": telemetry.get("reinforcement_source"),
                    "reinforcement_pattern": telemetry.get("reinforcement_pattern"),
                    "stimulus_pulse_count": telemetry.get("stimulus_pulse_count"),
                    "stimulus_frequency_hz": telemetry.get("stimulus_frequency_hz"),
                    "frontal_wall_triggered": telemetry.get("frontal_wall_triggered", False),
                    "frontal_wall_near": telemetry.get("frontal_wall_near", False),
                    "frontal_wall_distance_cells": telemetry.get("frontal_wall_distance_cells"),
                    "frontal_wall_distance_threshold": telemetry.get("frontal_wall_distance_threshold"),
                    "frontal_wall_pulses_per_decision": telemetry.get("frontal_wall_pulses_per_decision"),
                    "memory_sha256": (telemetry.get("memory") or {}).get("sha256"),
                }
            )
            playback.append(public_state)
            pump.submit(state)
            print(
                "MALECNS_DECISION",
                index,
                "stage=", state.get("curriculum_stage"),
                "kind=", state.get("state_kind"),
                "raw_action=", state.get("raw_brain_action") or state.get("decision_action") or state["last_action"],
                "applied_action=", state.get("applied_action") or state["last_action"],
                "override=", state.get("action_overridden", False),
                "food_odor=", round(float(food_odor.get("intensity") or 0.0), 3),
                "danger_odor=", round(float(danger_odor.get("intensity") or 0.0), 3),
                "world_ticks=", state.get("total_world_ticks", 0),
                flush=True,
            )
    finally:
        pump.close()

    session.save()
    final_state = _public_goal_state(session.snapshot())
    clears_after = int(final_state.get("total_clears") or 0)
    finished = time.time()
    body: dict[str, Any] = {
        "schema": "neurofly-self-training-v3" if curriculum else "neurofly-self-training-v2",
        "passed": True,
        "backend": "malecns",
        "neural_activity_verified": True,
        "goal": "maze_cleared",
        "stonkfly_commit": STONKFLY_COMMIT,
        "seed": seed,
        "steps": steps,
        "playback_steps": len(playback),
        "world_tick_seconds": final_state.get("world_tick_seconds", world_tick_seconds),
        "base_world_tick_seconds": world_tick_seconds,
        "world_states_seen": world_states_seen,
        "live_published": pump.published,
        "curriculum": curriculum,
        "curriculum_version": final_state.get("curriculum_version") if curriculum else None,
        "olfaction_model": OLFACTION_MODEL if curriculum else None,
        "olfaction": brain.olfaction_report if curriculum else None,
        "started_unix": started,
        "finished_unix": finished,
        "wall_seconds": round(finished - started, 6),
        "host": {
            "platform": platform.platform(),
            "python": platform.python_version(),
        },
        "preflight": preflight,
        "checkpoint": str(checkpoint),
        "reward_policy": {
            "step": -0.01,
            "food": 1.0,
            "energy_food": 2.0,
            "captured": -10.0,
            "maze_cleared": 100.0,
        },
        "clears_before": clears_before,
        "clears_after": clears_after,
        "batch_clears": max(0, clears_after - clears_before),
        "observations": observations,
        "trajectory": list(playback),
        "final_state": final_state,
    }
    body["receipt_sha256"] = _digest_json(body)
    receipt.parent.mkdir(parents=True, exist_ok=True)
    temporary = receipt.with_suffix(receipt.suffix + ".partial")
    temporary.write_text(json.dumps(body, indent=2, sort_keys=True) + "\n")
    temporary.replace(receipt)
    return body


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Run resumable goal-driven MaleCNS self-training")
    parser.add_argument("--steps", type=int, default=1200)
    parser.add_argument("--checkpoint", default="runs/free-malecns/brain.npz")
    parser.add_argument("--receipt", default="runs/free-malecns/self-training-receipt.json")
    parser.add_argument("--seed", type=int, default=109)
    parser.add_argument("--playback-steps", type=int, default=240)
    parser.add_argument("--world-tick-seconds", type=float, default=0.5)
    parser.add_argument("--curriculum", action="store_true")
    parser.add_argument("--random-maze", action="store_true", help="Use separate checkpoints and disable live publishing")
    parser.add_argument("--verified-random-live", action="store_true",
                        help="Enable the existing relay after verified random-maze publication")
    parser.add_argument("--allow-low-memory", action="store_true")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    result = run_self_training(
        steps=args.steps,
        checkpoint=args.checkpoint,
        receipt=args.receipt,
        seed=args.seed,
        playback_steps=args.playback_steps,
        world_tick_seconds=args.world_tick_seconds,
        curriculum=args.curriculum,
        random_maze=args.random_maze,
        verified_random_live=args.verified_random_live,
        allow_low_memory=args.allow_low_memory,
    )
    final_state = result["final_state"]
    summary = {
        "passed": result["passed"],
        "goal": result["goal"],
        "steps": result["steps"],
        "batch_clears": result["batch_clears"],
        "total_clears": result["clears_after"],
        "curriculum_stage": final_state.get("curriculum_stage"),
        "curriculum_stage_name": final_state.get("curriculum_stage_name"),
        "olfaction_model": result.get("olfaction_model"),
        "world_states_seen": result["world_states_seen"],
        "live_published": result["live_published"],
        "receipt_sha256": result["receipt_sha256"],
    }
    print(json.dumps(summary, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())