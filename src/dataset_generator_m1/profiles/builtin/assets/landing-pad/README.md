# Pad asset roots

Uses the maintained ground backgrounds and base artwork in `foregrounds/landing_pad_foregrounds`:

- `landing-base.png` (or `landing_base` / `landing-base/...` / `landing_base/...`) maps to class `0` (`landing_base`).
- `takeoff-base.png` (or `takeoff_base` / `takeoff-base/...` / `takeoff_base/...`) maps to class `1` (`takeoff_base`).

Replace the foreground root in a local composer with your own artwork following those class stems or
subdirectories; both declared classes must be populated and unrecognized filenames fail validation.
Every non-transparent pixel belongs to its mapped pad class.

Specific to `landing-pad`: it reads artwork from the repository, so it needs a checkout. Use `builtin:assets/standard` for your own images.
