#!/bin/bash
# Makes target/atmos and target/check. Needs Xcode's command line tools and Rust.
set -e
cd "$(dirname "$0")"
mkdir -p target/c
(cd decode && cargo build -q --release) &
cp check.swift target/c/main.swift   # the file that begins has to have this name
with="-O -swift-version 5 -target arm64-apple-macos15.0 -import-objc-header atmos.h"
swiftc $with -o target/check target/c/main.swift sound.swift
wait $!
swiftc $with -o target/atmos main.swift sound.swift decode/target/release/libdecode.a
