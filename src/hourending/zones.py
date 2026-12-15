"""ERCOT weather zones and the airport stations that stand in for each one's weather."""

from __future__ import annotations

from typing import Final

ZONES: Final = ("COAST", "EAST", "FWEST", "NORTH", "NCENT", "SOUTH", "SCENT", "WEST")
SYSTEM: Final = "ERCOT"
SERIES: Final = (SYSTEM, *ZONES)

ZONE_NAMES: Final[dict[str, str]] = {
    "ERCOT": "ERCOT system",
    "COAST": "Coast",
    "EAST": "East",
    "FWEST": "Far West",
    "NORTH": "North",
    "NCENT": "North Central",
    "SOUTH": "South",
    "SCENT": "South Central",
    "WEST": "West",
}

#: Spellings used by the different ERCOT and EIA products.
ALIASES: Final[dict[str, str]] = {
    "COAST": "COAST",
    "COAS": "COAST",
    "EAST": "EAST",
    "FWEST": "FWEST",
    "FWES": "FWEST",
    "FAR_WEST": "FWEST",
    "FAR WEST": "FWEST",
    "FARWEST": "FWEST",
    "NORTH": "NORTH",
    "NRTH": "NORTH",
    "NCENT": "NCENT",
    "NCEN": "NCENT",
    "NORTH_C": "NCENT",
    "NORTH CENTRAL": "NCENT",
    "NORTHCENTRAL": "NCENT",
    "SOUTH": "SOUTH",
    "SOUT": "SOUTH",
    "SOUTHERN": "SOUTH",
    "SCENT": "SCENT",
    "SCEN": "SCENT",
    "SOUTH_C": "SCENT",
    "SOUTH CENTRAL": "SCENT",
    "SOUTHCENTRAL": "SCENT",
    "WEST": "WEST",
    "ERCOT": "ERCOT",
    "TOTAL": "ERCOT",
    "SYSTEMTOTAL": "ERCOT",
}


def canonical(name: str) -> str:
    return ALIASES[name.strip().upper()]


#: Stations with both GFS MOS and NBM text forecasts back to 2018 or earlier. The first in each
#: list is the largest city, and takes half the weight when weights are not equal.
STATIONS: Final[dict[str, tuple[str, ...]]] = {
    "COAST": ("KIAH", "KHOU", "KGLS", "KVCT"),
    "EAST": ("KTYR", "KLFK"),
    "FWEST": ("KMAF", "KINK"),
    "NORTH": ("KSPS", "KPRX"),
    "NCENT": ("KDFW", "KACT", "KMWL"),
    "SOUTH": ("KCRP", "KMFE", "KLRD", "KBRO"),
    "SCENT": ("KAUS", "KSAT"),
    "WEST": ("KABI", "KSJT", "KJCT"),
}

ALL_STATIONS: Final = tuple(s for group in STATIONS.values() for s in group)
