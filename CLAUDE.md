# Working on Sushruta

A ROS 2 Jazzy package (`sushruta_hcc`) that runs the five Healthcare Challenge orders against the official Hospital
Controller, plus the project website in `website/`. Simulation only.

## Before you say you are done

Run the `verify` skill (`.claude/skills/verify/SKILL.md`) and report its RESULT line. If a check could not run, say so.

## Do not

- Commit rulebook text, rule-derived scenario data, the licensed arena model, or anything from `~/.config/sushruta_hcc/`.
  This repository is public. `.gitignore` lists the patterns.
- Count a simulated step as achieved, or call the results official. They are a self-assessment in simulation.
- Type a result by hand. The numbers between the `RESULTS:` markers in `README.md` come from the referee reports in
  `docs/example_reports/`.
- Change the Hospital Controller. The package works with it as published.
- Loosen a referee rule so that a run passes.
- Push to `main`. Work on a branch. The owner decides on the merge.

## Good to know

- `config/assumptions.yaml` holds every value the public material does not give. Say so when you change one.
- Clone the repository as `sushruta_hcc`: the folder name must match the package name.
- `website/README.md` says how the page data is built and what cannot be rebuilt from this repository.
- `README.md` has the module map under "Source files".
