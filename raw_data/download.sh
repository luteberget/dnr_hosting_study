#!/bin/sh
# Fetches every file listed in raw_data/SHA256SUMS that is missing, then checks all checksums. Some sites refuse
# scripts (Zenodo, which holds the CINELDI files, answers 403 at times). A file that cannot be fetched is listed at the
# end with its address, to download by hand in a browser. Then run this script again to check every file.
set -eu
cd "$(dirname "$0")"
OEDI=https://oedi-data-lake.s3.amazonaws.com/SMART-DS/v1.0/2018/GSO
ZENODO=https://zenodo.org/records/7703070/files
METEO="https://archive-api.open-meteo.com/v1/archive?latitude=59.67&longitude=9.65&start_date=2017-12-31&end_date=2019-01-01"

url_of() {
    case $1 in
        smartds/GSO_urban/profiles/*) echo "$OEDI/urban-suburban/profiles/${1#smartds/GSO_urban/profiles/}" ;;
        smartds/GSO_industrial/profiles/*) echo "$OEDI/industrial/profiles/${1#smartds/GSO_industrial/profiles/}" ;;
        smartds/GSO_urban/*) echo "$OEDI/urban-suburban/scenarios/base_timeseries/opendss/${1#smartds/GSO_urban/}" ;;
        smartds/GSO_industrial/*) echo "$OEDI/industrial/scenarios/base_timeseries/opendss/${1#smartds/GSO_industrial/}" ;;
        cineldi/*) echo "$ZENODO/${1#cineldi/}?download=1" ;;
        met/kongsberg_2018.csv) echo "$METEO&hourly=temperature_2m&timezone=GMT&format=csv" ;;
        met/kongsberg_2018_irradiance.csv) echo "$METEO&hourly=global_tilted_irradiance,shortwave_radiation&tilt=35&azimuth=0&timezone=GMT&format=csv" ;;
    esac
}

missing() {
    awk '{print $2}' SHA256SUMS | while read -r f; do [ -s "$f" ] || echo "$f"; done
}

# a failed download leaves no file behind
missing | while read -r f; do echo "$f $(url_of "$f")"; done |
    xargs -r -n 2 -P 6 sh -c 'mkdir -p "$(dirname "$0")" && curl -sSf --retry 3 -o "$0" "$1" || rm -f "$0"' || true

left=$(missing)
if [ -n "$left" ]; then
    echo
    echo "These files could not be downloaded. Open each address in a browser and save the file under raw_data/ at"
    echo "the path shown. Then run raw_data/download.sh again, which checks every file."
    echo "$left" | while read -r f; do
        echo
        echo "  raw_data/$f"
        echo "    $(url_of "$f")"
    done
    exit 1
fi
sha256sum -c --quiet SHA256SUMS
echo "raw_data is complete and every checksum matches"
