#!/usr/bin/env bash
set -eu
python3 "$(dirname "$0")/../files/harness/build_fixture.py" stuck-lanes ./fixture
