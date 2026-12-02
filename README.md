# Cosa V2 for Home Assistant (experimental)

Unofficial custom integration for Cosa thermostats, using the Cosa cloud.
The normal Home Assistant setup path reads temperature, humidity, target
temperature, operating mode and freshness. Physical writes remain disabled
by default. The staged preview/window logic is experimental; there is no
public configuration UI for the optional contact sensor in this candidate.
Do not use it as a safety-critical heating controller.

## Installation (manual)
Copy custom_components/cosa_v2 into the Home Assistant config
custom_components directory, restart Home Assistant and add Cosa V2
from Settings > Devices & services. Supply your own account in Home
Assistant. Do not share account credentials, tokens or diagnostics.
The existing Cosa integration can remain installed; this uses cosa_v2.

## Development
Python 3.13.2+ (below 3.14 for the pinned Home Assistant test environment).
With uv, run the full offline test suite:

```sh
uv sync --group ha-test
uv run --group ha-test pytest -q
```

Test with synthetic inputs only.

This is an independent project, not an official Cosa integration.
The public edition includes the general integration and synthetic tests.
Apache-2.0; see LICENSE.

## FixtureKit-powered regression tests

This project uses [IoT FixtureKit](https://github.com/FlyzDev/fixturekit)
([PyPI](https://pypi.org/project/iot-fixturekit/)) to turn synthetic Cosa API
responses into small, reproducible regression fixtures.

| Stage | What happens |
| --- | --- |
| Input | A synthetic endpoint response includes test-only metadata and credential placeholders. |
| Projection | An explicit policy retains seven endpoint fields required by the parser and drops three unselected fields. |
| Audit | FixtureKit checks the resulting fixture for known sensitive patterns. |
| Contract test | The actual Cosa parser verifies temperature, target temperature, humidity, mode and boiler state. |

The [source input](tests/fixture_sources/cosa-endpoint-input.json),
[projection policy](tests/fixture_sources/cosa-endpoint-policy.json),
[generated fixture](tests/fixtures/cosa-endpoint.json) and
[regression tests](tests/test_fixturekit_consumer.py) are included in this
repository. Regeneration is checked by the test suite, so changes to the
fixture contract remain reproducible.

A synthetic snapshot-ordering regression also exercises the real Cosa
coordinator: an older response cannot replace or escape the last
accepted snapshot, and a subsequent fresh response can recover normally.
The coordinator also rejects completion of a refresh after shutdown.
These are offline tests with controlled timestamps, not observations
from physical devices.


To regenerate and audit the sample after installing the development dependencies:

```sh
uv run iot-fixturekit tests/fixture_sources/cosa-endpoint-input.json \
  --policy tests/fixture_sources/cosa-endpoint-policy.json --profile cosa \
  > tests/fixtures/cosa-endpoint.json
uv run iot-fixture-audit tests/fixtures/cosa-endpoint.json
uv run --group ha-test python -m pytest tests/test_fixturekit_consumer.py -q
```

FixtureKit is pinned to 0.1.0a9 as a **development-only dependency**; Home
Assistant users do not need to install it. This is an internal, first-party
consumer project, not an independent endorsement. The sample is entirely
synthetic. Projection is an allowlist, not automatic anonymization; the
generic audit recognizes the exact normalized `authToken` key and checks
selected credential-bearing URI patterns,
but cannot recognize every credential field. Never commit actual device captures or account identifiers.
Review all fixtures manually.

### Virtual-time scenario preview

The optional [scenario tests](scenario_tests/README.md) exercise the actual
Cosa coordinator's freshness boundary and recovery through the published
FixtureKit Scenario Preview P1. A separate CI job verifies the source ZIP
and installs the pinned scenario dependencies; the standard development
and replay suites retain their existing A9 dependency. No physical device
or network transport is used during the scenario tests.

### Offline HTTP replay

The optional test suite combines FixtureKit projection with
[VCR.py](https://github.com/kevin1024/vcrpy) (MIT) to exercise the actual
read-only Cosa API client through aiohttp. It uses exclusively synthetic
responses, with replay recording disabled and normal DNS/socket-connect
paths mocked. Cases cover successful reads, HTTP errors, invalid JSON,
temperature type drift, failure followed by a successful subsequent read,
and rejection of an unmatched request body. No real network sandbox or
automatic retry guarantee is implied.

```sh
uv run --python 3.13 --group ha-test --group replay pytest replay_tests -q
```

VCR.py is a development-only dependency, not a Home Assistant runtime
requirement. The standalone GitHub CI job uses Home Assistant 2025.12.5.
Do not put actual account or device data into replay cassettes.


## Documentation index

A concise [machine-readable documentation index](llms.txt) links to the actual features, usage and limitations of this project.
