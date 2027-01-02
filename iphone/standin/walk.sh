#!/bin/bash
# walk.sh NAME PHONE : all tests in that simulator, its pictures go to build/pictures/NAME
set -o pipefail
until xcrun simctl list devices | grep "$2" | grep -q Shutdown; do sleep 1; done   # its first start is over
xcrun simctl bootstatus "$2" -b > /dev/null
xcrun simctl status_bar "$2" override --time 9:41 --batteryState charged --batteryLevel 100 --wifiBars 3 --cellularBars 4
python3 standin/pc.py "build/pictures/$1" & pc=$!
xcodebuild test-without-building -scheme StremioRemote -destination "id=$2" -derivedDataPath build | xcbeautify --renderer github-actions
result=$?
kill $pc
xcrun simctl shutdown "$2"
exit $result
