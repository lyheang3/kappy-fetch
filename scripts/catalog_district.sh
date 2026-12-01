#!/bin/sh
set -eu

if [ "$#" -ne 3 ]; then
    printf '%s\n' 'Usage: sh scripts/catalog_district.sh cambodia.osm.pbf district-boundary.geojson new-output-directory' >&2
    exit 2
fi

snapshot=$1
boundary=$2
output=$3
umask 077
mkdir -- "$output"
osmium extract -s smart -p "$boundary" "$snapshot" -o "$output/district.osm.pbf"
osmium tags-filter "$output/district.osm.pbf" \
    nwr/amenity=restaurant,cafe,fast_food,food_court,ice_cream,bar,pub \
    nwr/shop=bakery,confectionery,coffee,tea -o "$output/food.osm.pbf"
osmium export -a type,id --geometry-types=point,polygon "$output/food.osm.pbf" -o "$output/leads.geojson"
sha256sum -- "$snapshot" "$boundary" > "$output/provenance.sha256"
