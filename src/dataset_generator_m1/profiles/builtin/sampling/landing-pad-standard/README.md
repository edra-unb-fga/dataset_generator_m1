# Editable multi-pad starter

Requests two to six pads whose longest side is 0.10–0.21 of the camera width. These deliberately modest starting values
are uncalibrated, not a validated count distribution. Inspect requested versus accepted counts.
`count_policy: best-effort` keeps surviving instances; `require-count` rejects incomplete candidates
within the configured candidate limit. Neither policy guarantees dataset-wide class quotas.

Specific to `landing-pad` because its sizes and counts were chosen for that artwork. Use `builtin:sampling/standard` for other families.
