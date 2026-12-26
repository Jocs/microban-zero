# Repository Guidelines

## Project Structure

Read `MVP.md` for milestones, joint mappings, and acceptance criteria. `CODEX-PROMPT.md` summarizes the first implementation task. The design notes in `references/` and the offline tools in `references/bench/` are for comparison and testing. Keep production code independent of them.

For the first software milestone (M0), follow the layout proposed in `MVP.md` §3. Put the `mb` CLI and control logic in `src/`, joint definitions in `configs/`, model assets in `models/`, and application tests in `tests/`. Exclude `runs/` (generated reports) and `local/` (per-robot data) from commits.

## Mechanical Design

**Preserve the original design. Make the smallest changes needed for hardware compatibility.** Start from the original Rhoban Microban STEP assembly mapped in `hardware/cad/original.py`. Reuse unchanged parts as-is. Preserve the exterior, proportions, and all 19 joint axes. Limit edits to local, parametric changes required to fit the HD-1910-C001, Radxa ZERO 3W, and Pollen C1. Document the specific fit or clearance issue behind each change and verify it with `make cad ARGS=--fetch`.

## Local Development Commands

The bench tools use only the Python 3.10+ standard library and need no build step. From the repository root, run `cd references/bench` first.

- `python3 -B -m unittest -v` runs the tests in `test_bench.py`.
- `python3 bench.py geometry` calculates reference mass and joint distances.
- `python3 bench.py budget 19` estimates bus transmission time for 19 servos.
- `python3 bench.py log example.synthetic.jsonl` summarizes timing and sample freshness. Expect one stale sample and one bus error.
- `python3 bench.py audit calibration.template.json` should exit with code 2 and report 22 missing entries in the blank template.

The root commands `make setup`, `make test`, `make demo`, `make sim-smoke`, `make replay`, and `make view` are planned for M0.

## Coding Style and Naming

Use four spaces for Python indentation, `snake_case` for functions and fields, and `PascalCase` for classes. Include units in names such as `imu_age_ms`. No formatter or linter is configured. Derive all 19 joint mappings from one definition. Keep `head` independent of the 18 gait outputs.

## Testing and Safety

Use `unittest` for bench tests. Name files `test_*.py` and methods `test_*`. Cover valid inputs and failures such as duplicate IDs or reversed joint order. No coverage threshold is configured. Keep tests offline, leave motion disabled, and never copy synthetic values into real calibrations.

For M0, assert that the 600-frame demo suppresses new targets at frame 400, latches the fault at 401, and stays disabled when IMU samples resume at 405. Verify that replay detects one altered output.

## Commits and Pull Requests

No Git history is available here. Prefer short imperative subjects such as `Reject duplicate servo IDs`. In pull requests, link related issues, explain the change, and list commands run, results, and skipped checks. Include screenshots for viewer changes and distinguish mock, simulation, and hardware evidence.
