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
Python 3.13 or 3.14. Install the test dependencies in a virtual environment
and run python -m pytest -q. Home Assistant-dependent tests require a
compatible Home Assistant installation. Test with synthetic inputs only.

This is an independent project, not an official Cosa integration.
The public edition includes the general integration and synthetic tests.
Apache-2.0; see LICENSE.

FixtureKit is a development-only dependency for generating and checking
synthetic fixtures, not a Home Assistant runtime requirement.
