# Stage 2 food-scent left/right contrast
This diagnostic starts two independent copies of an authorized, frozen Stage 2
checkpoint (brain, maze and decoder). It does not run via production schedules or
write live telemetry. The baseline is unchanged; the candidate increases the
left/right contrast of sufficiently strong existing food signals (up to 25%,
bounded to 0–1), preserving their average and the front/back and danger signals.
Rewards, stage rules and neural action selection are unchanged.

On a host that passes the standard full MaleCNS preflight:
```sh
python -m neurofly.food_odor_ab --source-dir /path/to/frozen-stage2 --work-dir /path/to/new-ab-run
```

The existing Stage 2 test map and initial positions are matched; this experiment
does not combine the separate randomized-map candidate. The two arms may diverge
after the first decision. The report labels unequal applied-decision counts,
predator exposure (world ticks), or end stages as an exposure mismatch. Even
when matched, a single run is exploratory, not evidence of improved foraging.
Use multiple predeclared starting checkpoints before considering rollout.
