"""Whether a job's location fits the places a resume searches, for jobs found earlier (before a place such as
Worldwide was removed). LinkedIn's own search already keeps to the chosen places.

Nothing here is a fixed list of countries or cities: what a place looks like is learned from the jobs LinkedIn
returned for it (for "India": "Pune, Maharashtra, India", "Greater Hyderabad Area", ...). A job fits a place when
its location shares a word with those locations, or names the place itself. A place nothing is known about yet
keeps every job, rather than guessing.
"""
import re

from jobbot.automation.linkedin import WORLDWIDE

# Words that say nothing about where a place is.
GENERIC = {"area", "greater", "region", "metropolitan", "metro", "city", "district", "urban", "rural", "remote",
           "hybrid", "onsite", "state", "province", "county", "capital", "new", "north", "south", "east", "west",
           "central", "division", "and", "the", "of", "on", "upon", "de", "la", "el", "san", "saint", "st"}


def words(location: str) -> set[str]:
    return {w for w in re.findall(r"[a-z]+", (location or "").lower()) if len(w) > 2 and w not in GENERIC}


def learn(rows) -> dict[str, set[str]]:
    """{place: location words} from (found_in, location) pairs of jobs already seen."""
    known: dict[str, set[str]] = {}
    for found_in, location in rows:
        if found_in and found_in.lower() not in WORLDWIDE:
            known.setdefault(found_in.lower(), set()).update(words(location))
    return known


def fits(location: str, places: list[str], known: dict[str, set[str]]) -> bool:
    loc = words(location)
    if not loc:
        return True
    for place in (p.lower().strip() for p in places):
        if not place or place in WORLDWIDE or words(place) & loc:
            return True
        seen = known.get(place, set())
        if not seen or seen & loc:
            return True  # nothing learned about this place yet, or the job is in a known part of it
    return False
