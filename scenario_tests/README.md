# FixtureKit Scenario Preview P1 consumer

This optional development test uses the published source ZIP, not the installed
Core API alone. The standard offline and VCR suites keep their existing A9 pin.
The separate scenario job installs the archive's hash-pinned A10 dependencies
in its own environment, alongside Home Assistant 2025.12.5. No runtime
integration dependency changes.

The CI job downloads the fixed P1 ZIP from the project's public Pages site,
checks its exact SHA-256 before extraction, and imports the extracted scenario
runner through PYTHONPATH. Installation requires network access; the actual
scenario runs without real HTTP, devices or credentials. The trusted callback
uses the real Cosa parser and coordinator with an in-memory API boundary.

Six observations cover initial unavailability, first success, 119999/120000 ms
freshness boundary, prolonged outage and recovery. The callback substitutes
only the synthetic snapshot timestamp. The tests also check failed polls and
incorrect expectations. No HA entity lifecycle or real transport claim.

See the separate `scenario-preview` CI job in `.github/workflows/ci.yml` for the
exact setup. This is first-party consumer evidence, not independent adoption.
The P1 package is experimental, and the consumer's Python 3.13 environment is
separately tested from the package's documented Python 3.12 setup.
