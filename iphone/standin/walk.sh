#!/bin/bash
# walk.sh NAME PHONE : all tests in that simulator, its pictures go to build/pictures/NAME
set -o pipefail
until [ -e "$RUNNER_TEMP/ready" ]; do sleep 1; done   # the first start of both is over
xcrun simctl bootstatus "$2" -b > /dev/null
xcrun simctl status_bar "$2" override --time 9:41 --batteryState charged --batteryLevel 100 --wifiBars 3 --cellularBars 4
python3 standin/pc.py "build/pictures/$1" & pc=$!
# a test that hangs is ended after three minutes, and the others still run
xcodebuild test-without-building -scheme StremioRemote -destination "id=$2" -derivedDataPath build \
  -test-timeouts-enabled YES -default-test-execution-time-allowance 180 "${@:3}" | xcbeautify --renderer github-actions
result=$?
kill $pc
xcrun simctl shutdown "$2"
exit $result
