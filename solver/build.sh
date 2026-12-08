#!/bin/sh
# Builds pgo-driver against PGO with our patches. The submodule pgo/ stays at the official commit. Its files are
# copied to build/pgo/, the patches of pgo-patches/ are applied there in order, and PGO and pgo-driver are built.
# The driver ends up in build/bin/pgo-driver.dll.
set -eu
cd "$(dirname "$0")"
rm -rf build/pgo
mkdir -p build/pgo
git -C pgo archive HEAD | tar -x -C build/pgo
for p in pgo-patches/*.patch; do
    git apply --directory=build/pgo "$p"
done
export DOTNET_CLI_TELEMETRY_OPTOUT=1 DOTNET_NOLOGO=1
dotnet build pgo-driver -c Release -o build/bin -m:1 --disable-build-servers -v quiet -nologo
