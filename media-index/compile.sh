#!/bin/sh
set -eu
cd "$(dirname "$0")"
: "${ANDROID_JAR:?Path to Android 33 android.jar}"
: "${R8_JAR:?Path to R8 jar}"
tmp=$(mktemp -d)
trap 'rm -r -- "$tmp"' EXIT
javac -source 8 -target 8 -Xlint:-options -classpath "$ANDROID_JAR" -d "$tmp" SharedIndexer.java
java -cp "$R8_JAR" com.android.tools.r8.D8 --lib "$ANDROID_JAR" --min-api 33 --output "$tmp" "$tmp"/local/redroid/*.class
cp "$tmp/classes.dex" shared-index.dex
