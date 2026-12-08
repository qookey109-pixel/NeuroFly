"""Seeded, connected maze variants for the isolated training curriculum."""
from __future__ import annotations

from random import Random

from .maze_runtime import VECTORS

Point = tuple[int, int]


def _connected(cells: set[Point], start: Point) -> bool:
    seen = {start}
    pending = [start]
    while pending:
        x, y = pending.pop()
        for dx, dy in VECTORS.values():
            point = (x + dx, y + dy)
            if point in cells and point not in seen:
                seen.add(point)
                pending.append(point)
    return len(seen) == len(cells)


def wall_signature(grid: list[list[str]]) -> tuple[tuple[bool, ...], ...]:
    return tuple(tuple(cell == "#" for cell in row) for row in grid)


def randomized_layout(
    canonical: list[list[str]], rng: Random, previous: tuple[tuple[bool, ...], ...] | None
) -> tuple[list[list[str]], dict[str, int | str], list[dict[str, int]]]:
    rows, cols = len(canonical), len(canonical[0])
    interior = [(x, y) for y in range(1, rows - 1) for x in range(1, cols - 1)]
    budget = sum(canonical[y][x] == "#" for x, y in interior)
    baseline = wall_signature(canonical)
    for _ in range(16):
        order = interior[:]
        rng.shuffle(order)
        fly_x, fly_y = order.pop()
        open_cells = set(interior)
        blocked = 0
        for point in order:
            open_cells.remove(point)
            if _connected(open_cells, (fly_x, fly_y)):
                blocked += 1
                if blocked == budget:
                    break
            else:
                open_cells.add(point)
        if blocked != budget:
            continue
        grid = [
            ["." if (x, y) in open_cells else "#" for x in range(cols)]
            for y in range(rows)
        ]
        if wall_signature(grid) in (baseline, previous):
            continue
        candidates = [
            (x, y) for x, y in sorted(open_cells)
            if abs(x - fly_x) + abs(y - fly_y) >= 6
        ]
        if len(candidates) < 2:
            continue
        spawns = rng.sample(candidates, 2)
        directions = [
            direction for direction, (dx, dy) in VECTORS.items()
            if (fly_x + dx, fly_y + dy) in open_cells
        ]
        fly = {"x": fly_x, "y": fly_y, "dir": rng.choice(directions)}
        occupied = {(fly_x, fly_y), *spawns}
        for x, y in occupied:
            grid[y][x] = " "
        # Preserve the canonical amount of energy food, without a fixed location.
        energy_count = sum(canonical[y][x] != "#" for x, y in (
            (1, rows - 2), (cols - 2, 1), (8, 6), (15, 11)
        ))
        for x, y in rng.sample(sorted(open_cells - occupied), energy_count):
            grid[y][x] = "o"
        return grid, fly, [{"x": x, "y": y} for x, y in spawns]
    raise RuntimeError("Could not generate a connected, distinct maze with safe spawns")
