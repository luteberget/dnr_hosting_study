#!/bin/sh
# Fetches every file listed in raw_data/SHA256SUMS that is missing, then checks all checksums.
set -eu
cd "$(dirname "$0")"
OEDI=https://oedi-data-lake.s3.amazonaws.com/SMART-DS/v1.0/2018/GSO
ZENODO=https://zenodo.org/records/7703070/files
METEO="https://archive-api.open-meteo.com/v1/archive?latitude=59.67&longitude=9.65&start_date=2017-12-31&end_date=2019-01-01"
awk '{print $2}' SHA256SUMS | while read -r f; do
    [ -s "$f" ] && continue
    case $f in
        smartds/GSO_urban/profiles/*) echo "$f $OEDI/urban-suburban/profiles/${f#smartds/GSO_urban/profiles/}" ;;
        smartds/GSO_industrial/profiles/*) echo "$f $OEDI/industrial/profiles/${f#smartds/GSO_industrial/profiles/}" ;;
        smartds/GSO_urban/*) echo "$f $OEDI/urban-suburban/scenarios/base_timeseries/opendss/${f#smartds/GSO_urban/}" ;;
        smartds/GSO_industrial/*) echo "$f $OEDI/industrial/scenarios/base_timeseries/opendss/${f#smartds/GSO_industrial/}" ;;
        cineldi/*) echo "$f $ZENODO/${f#cineldi/}?download=1" ;;
        met/kongsberg_2018.csv) echo "$f $METEO&hourly=temperature_2m&timezone=GMT&format=csv" ;;
        met/kongsberg_2018_irradiance.csv) echo "$f $METEO&hourly=global_tilted_irradiance,shortwave_radiation&tilt=35&azimuth=0&timezone=GMT&format=csv" ;;
    esac
done | xargs -r -n 2 -P 6 sh -c 'mkdir -p "$(dirname "$0")" && curl -sSf --retry 3 -o "$0" "$1"'
sha256sum -c --quiet SHA256SUMS
