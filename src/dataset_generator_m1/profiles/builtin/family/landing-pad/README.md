# Two-class landing and takeoff pads

`landing-pad` distinguishes two pad designs while labeling each complete flat printed mat/panel,
including its coloured base:

- `0`: `landing_base` (square `landing-base.png` design)
- `1`: `takeoff_base` (rectangular `takeoff-base.png` design)

Geometry, rendering and full/visible mask evidence use the shared planar implementation. Aspect
ratios and source design identity are preserved across generation, pool evidence, export and
evaluation. Historical one-class (`pad`) pools remain readable for inspection, comparison,
evaluation and separate export, but cannot resume under the two-class contract. The shipped
fixture is for workflow validation; it does not establish real-world capture or appearance
statistics.
