"""Lightweight, offline geocoding for news items.

GDELT's article endpoint does not return event coordinates, only the
publication's source country. We use a curated list of countries and cities
relevant to the semiconductor/telecom supply chain, then fall back to the
company headquarters and mark that location as inferred.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

# canonical name -> (centroid lat, centroid lon, accepted aliases)
_COUNTRIES: dict[str, tuple[float, float, tuple[str, ...]]] = {
    "United States": (
        39.8283,
        -98.5795,
        ("united states", "united states of america", "usa", "u.s.", "u.s.a.", "america"),
    ),
    "China": (35.8617, 104.1954, ("china", "mainland china", "people's republic of china")),
    "Taiwan": (23.6978, 120.9605, ("taiwan", "taiwan region", "republic of china")),
    "Japan": (36.2048, 138.2529, ("japan",)),
    "South Korea": (
        35.9078,
        127.7669,
        ("south korea", "korea, republic of", "republic of korea", "korea", "south korean"),
    ),
    "North Korea": (40.3399, 127.5101, ("north korea",)),
    "Netherlands": (52.1326, 5.2913, ("netherlands", "the netherlands", "holland")),
    "Germany": (51.1657, 10.4515, ("germany", "deutschland")),
    "France": (46.2276, 2.2137, ("france",)),
    "United Kingdom": (
        55.3781,
        -3.436,
        ("united kingdom", "uk", "great britain", "britain", "england", "scotland", "wales"),
    ),
    "Ireland": (53.1424, -7.6921, ("ireland",)),
    "Sweden": (60.1282, 18.6435, ("sweden",)),
    "Finland": (61.9241, 25.7482, ("finland",)),
    "Norway": (60.472, 8.4689, ("norway",)),
    "Denmark": (56.2639, 9.5018, ("denmark",)),
    "India": (20.5937, 78.9629, ("india",)),
    "Vietnam": (14.0583, 108.2772, ("vietnam", "viet nam")),
    "Singapore": (1.3521, 103.8198, ("singapore",)),
    "Malaysia": (4.2105, 101.9758, ("malaysia",)),
    "Thailand": (15.87, 100.9925, ("thailand",)),
    "Indonesia": (-0.7893, 113.9213, ("indonesia",)),
    "Philippines": (12.8797, 121.774, ("philippines",)),
    "Israel": (31.0461, 34.8516, ("israel",)),
    "Switzerland": (46.8182, 8.2275, ("switzerland",)),
    "Italy": (41.8719, 12.5674, ("italy",)),
    "Spain": (40.4637, -3.7492, ("spain",)),
    "Portugal": (39.3999, -8.2245, ("portugal",)),
    "Belgium": (50.5039, 4.4699, ("belgium",)),
    "Austria": (47.5162, 14.5501, ("austria",)),
    "Poland": (51.9194, 19.1451, ("poland",)),
    "Czechia": (49.8175, 15.473, ("czechia", "czech republic")),
    "Hungary": (47.1625, 19.5033, ("hungary",)),
    "Romania": (45.9432, 24.9668, ("romania",)),
    "Greece": (39.0742, 21.8243, ("greece",)),
    "Ukraine": (48.3794, 31.1656, ("ukraine",)),
    "Russia": (61.524, 105.3188, ("russia",)),
    "Turkey": (38.9637, 35.2433, ("turkey", "türkiye")),
    "Canada": (56.1304, -106.3468, ("canada",)),
    "Mexico": (23.6345, -102.5528, ("mexico",)),
    "Brazil": (-14.235, -51.9253, ("brazil", "brasil")),
    "Argentina": (-38.4161, -63.6167, ("argentina",)),
    "Chile": (-35.6751, -71.543, ("chile",)),
    "Colombia": (4.5709, -74.2973, ("colombia",)),
    "Peru": (-9.19, -75.0152, ("peru",)),
    "Australia": (-25.2744, 133.7751, ("australia",)),
    "New Zealand": (-40.9006, 174.886, ("new zealand",)),
    "South Africa": (-30.5595, 22.9375, ("south africa",)),
    "Nigeria": (9.082, 8.6753, ("nigeria",)),
    "Kenya": (-0.0236, 37.9062, ("kenya",)),
    "Egypt": (26.8206, 30.8025, ("egypt",)),
    "Saudi Arabia": (23.8859, 45.0792, ("saudi arabia",)),
    "United Arab Emirates": (23.4241, 53.8478, ("united arab emirates", "uae")),
    "Qatar": (25.3548, 51.1839, ("qatar",)),
    "Morocco": (31.7917, -7.0926, ("morocco",)),
}

_COUNTRY_ALIASES: dict[str, str] = {}
for _canonical, (_lat, _lon, _aliases) in _COUNTRIES.items():
    _COUNTRY_ALIASES[_canonical.lower()] = _canonical
    for _alias in _aliases:
        _COUNTRY_ALIASES[_alias.lower()] = _canonical

# (city display name, canonical country, lat, lon)
_CITIES: tuple[tuple[str, str, float, float], ...] = (
    ("Santa Clara", "United States", 37.3541, -121.9552),
    ("Cupertino", "United States", 37.3229, -122.0322),
    ("San Francisco", "United States", 37.7749, -122.4194),
    ("San Diego", "United States", 32.7157, -117.1611),
    ("Palo Alto", "United States", 37.4419, -122.143),
    ("San Jose", "United States", 37.3382, -121.8863),
    ("Phoenix", "United States", 33.4484, -112.074),
    ("Austin", "United States", 30.2672, -97.7431),
    ("New York", "United States", 40.7128, -74.006),
    ("Washington", "United States", 38.9072, -77.0369),
    ("Seattle", "United States", 47.6062, -122.3321),
    ("Boise", "United States", 43.615, -116.2023),
    ("Boston", "United States", 42.3601, -71.0589),
    ("Ashburn", "United States", 39.0438, -77.4874),
    ("Harrodsburg", "United States", 37.7623, -84.8433),
    ("Hillsboro", "United States", 45.5229, -122.9898),
    ("Wilton", "United States", 41.195, -73.437),
    ("Taipei", "Taiwan", 25.033, 121.5654),
    ("Hsinchu", "Taiwan", 24.8138, 120.9675),
    ("Tainan", "Taiwan", 22.9999, 120.227),
    ("Kaohsiung", "Taiwan", 22.6273, 120.3014),
    ("Taichung", "Taiwan", 24.1477, 120.6736),
    ("Linkou", "Taiwan", 25.077, 121.365),
    ("Beijing", "China", 39.9042, 116.4074),
    ("Pequim", "China", 39.9042, 116.4074),
    ("Shanghai", "China", 31.2304, 121.4737),
    ("Xangai", "China", 31.2304, 121.4737),
    ("Shenzhen", "China", 22.5431, 114.0579),
    ("Zhengzhou", "China", 34.7466, 113.6254),
    ("Kunshan", "China", 31.385, 120.98),
    ("Guangzhou", "China", 23.1291, 113.2644),
    ("Suzhou", "China", 31.2989, 120.5853),
    ("Chengdu", "China", 30.5728, 104.0668),
    ("Nanjing", "China", 32.0603, 118.7969),
    ("Wuhan", "China", 30.5928, 114.3055),
    ("Seoul", "South Korea", 37.5665, 126.978),
    ("Icheon", "South Korea", 37.272, 127.435),
    ("Suwon", "South Korea", 37.2636, 127.0286),
    ("Pyeongtaek", "South Korea", 36.992, 127.1129),
    ("Asan", "South Korea", 36.7898, 127.0018),
    ("Hwaseong", "South Korea", 37.1995, 126.8312),
    ("Tokyo", "Japan", 35.6762, 139.6503),
    ("Kumamoto", "Japan", 32.8032, 130.7079),
    ("Hiroshima", "Japan", 34.3853, 132.4553),
    ("Yokohama", "Japan", 35.4437, 139.638),
    ("Amsterdam", "Netherlands", 52.3676, 4.9041),
    ("Veldhoven", "Netherlands", 51.403, 5.404),
    ("Eindhoven", "Netherlands", 51.4416, 5.4697),
    ("The Hague", "Netherlands", 52.0705, 4.3007),
    ("Rotterdam", "Netherlands", 51.9244, 4.4777),
    ("Berlin", "Germany", 52.52, 13.405),
    ("Dresden", "Germany", 51.0504, 13.7373),
    ("Munich", "Germany", 48.1351, 11.582),
    ("Frankfurt", "Germany", 50.1109, 8.6821),
    ("Stuttgart", "Germany", 48.7758, 9.1829),
    ("London", "United Kingdom", 51.5074, -0.1278),
    ("Cambridge", "United Kingdom", 52.2053, 0.1218),
    ("Manchester", "United Kingdom", 53.4808, -2.2426),
    ("Bristol", "United Kingdom", 51.4545, -2.5879),
    ("Stockholm", "Sweden", 59.3293, 18.0686),
    ("Kista", "Sweden", 59.405, 17.945),
    ("Gothenburg", "Sweden", 57.7089, 11.9746),
    ("Espoo", "Finland", 60.2055, 24.6559),
    ("Helsinki", "Finland", 60.1699, 24.9384),
    ("Tampere", "Finland", 61.4978, 23.761),
    ("Bengaluru", "India", 12.9716, 77.5946),
    ("Bangalore", "India", 12.9716, 77.5946),
    ("Hosur", "India", 12.7409, 77.8253),
    ("Chennai", "India", 13.0827, 80.2707),
    ("Mumbai", "India", 19.076, 72.8777),
    ("New Delhi", "India", 28.6139, 77.209),
    ("Pune", "India", 18.5204, 73.8567),
    ("Hyderabad", "India", 17.385, 78.4867),
    ("Hanoi", "Vietnam", 21.0278, 105.8342),
    ("Bac Giang", "Vietnam", 21.2731, 106.1946),
    ("Ho Chi Minh City", "Vietnam", 10.8231, 106.6297),
    ("Haiphong", "Vietnam", 20.8449, 106.6881),
    ("Singapore", "Singapore", 1.3521, 103.8198),
    ("Penang", "Malaysia", 5.4141, 100.3288),
    ("Kuala Lumpur", "Malaysia", 3.139, 101.6869),
    ("Johor", "Malaysia", 1.4927, 103.7414),
    ("Tel Aviv", "Israel", 32.0853, 34.7818),
    ("Haifa", "Israel", 32.794, 34.9896),
    ("Jerusalem", "Israel", 31.7683, 35.2137),
    ("Paris", "France", 48.8566, 2.3522),
    ("Grenoble", "France", 45.1885, 5.7245),
    ("Dublin", "Ireland", 53.3498, -6.2603),
    ("Cork", "Ireland", 51.8985, -8.4756),
    ("Zurich", "Switzerland", 47.3769, 8.5417),
    ("Geneva", "Switzerland", 46.2044, 6.1432),
    ("Basel", "Switzerland", 47.5596, 7.5886),
    ("Milan", "Italy", 45.4642, 9.19),
    ("Rome", "Italy", 41.9028, 12.4964),
    ("Madrid", "Spain", 40.4168, -3.7038),
    ("Barcelona", "Spain", 41.3874, 2.1686),
    ("Toronto", "Canada", 43.6532, -79.3832),
    ("Vancouver", "Canada", 49.2827, -123.1207),
    ("Montreal", "Canada", 45.5017, -73.5673),
    ("Mexico City", "Mexico", 19.4326, -99.1332),
    ("Monterrey", "Mexico", 25.6866, -100.3161),
    ("Sao Paulo", "Brazil", -23.5505, -46.6333),
    ("Brasilia", "Brazil", -15.7939, -47.8828),
    ("Moscow", "Russia", 55.7558, 37.6173),
    ("Kyiv", "Ukraine", 50.4501, 30.5234),
    ("Warsaw", "Poland", 52.2297, 21.0122),
    ("Wroclaw", "Poland", 51.1079, 17.0385),
    ("Prague", "Czechia", 50.0755, 14.4378),
    ("Vienna", "Austria", 48.2082, 16.3738),
    ("Brussels", "Belgium", 50.8503, 4.3517),
    ("Copenhagen", "Denmark", 55.6761, 12.5683),
    ("Oslo", "Norway", 59.9139, 10.7522),
    ("Sydney", "Australia", -33.8688, 151.2093),
    ("Melbourne", "Australia", -37.8136, 144.9631),
    ("Auckland", "New Zealand", -36.8485, 174.7633),
    ("Manila", "Philippines", 14.5995, 120.9842),
    ("Bangkok", "Thailand", 13.7563, 100.5018),
    ("Jakarta", "Indonesia", -6.2088, 106.8456),
    ("Istanbul", "Turkey", 41.0082, 28.9784),
    ("Ankara", "Turkey", 39.9334, 32.8597),
    ("Riyadh", "Saudi Arabia", 24.7136, 46.6753),
    ("Dubai", "United Arab Emirates", 25.2048, 55.2708),
    ("Abu Dhabi", "United Arab Emirates", 24.4539, 54.3773),
    ("Doha", "Qatar", 25.2854, 51.531),
    ("Cairo", "Egypt", 30.0444, 31.2357),
    ("Johannesburg", "South Africa", -26.2041, 28.0473),
    ("Lagos", "Nigeria", 6.5244, 3.3792),
    ("Nairobi", "Kenya", -1.2921, 36.8219),
    ("Buenos Aires", "Argentina", -34.6037, -58.3816),
    ("Santiago", "Chile", -33.4489, -70.6693),
    ("Bogota", "Colombia", 4.711, -74.0721),
    ("Lima", "Peru", -12.0464, -77.0428),
    ("Lisbon", "Portugal", 38.7223, -9.1393),
    ("Porto", "Portugal", 41.1579, -8.6291),
    ("Athens", "Greece", 37.9838, 23.7275),
    ("Budapest", "Hungary", 47.4979, 19.0402),
    ("Bucharest", "Romania", 44.4268, 26.1025),
)

_CITY_BY_NAME = {city.lower(): (city, country, lat, lon) for city, country, lat, lon in _CITIES}
_CITY_ALIASES = sorted(_CITY_BY_NAME, key=len, reverse=True)


@dataclass(frozen=True)
class LocationGuess:
    """Result of the offline location inference."""

    lat: float
    lon: float
    country: str
    place: str
    inferred: bool


def _contains_term(text: str, term: str) -> bool:
    return (
        re.search(
            r"(?<![0-9A-Za-zÀ-ÿ])" + re.escape(term) + r"(?![0-9A-Za-zÀ-ÿ])",
            text,
            re.IGNORECASE,
        )
        is not None
    )


def _country_guess(alias: str) -> LocationGuess | None:
    canonical = _COUNTRY_ALIASES.get(alias.strip().lower())
    if not canonical:
        return None
    lat, lon, _aliases = _COUNTRIES[canonical]
    return LocationGuess(lat=lat, lon=lon, country=canonical, place=canonical, inferred=True)


def infer_location(
    text: str,
    country_hint: str | None = None,
    fallback: tuple[float, float, str] | Any | None = None,
) -> LocationGuess | None:
    """Infer a location from a headline, a source-country hint or the HQ.

    Cities win over countries because they are more precise. Country-level
    results are flagged as inferred. If nothing is found, ``fallback`` (usually
    ``(lat, lon, country)`` or a Company object) is used and marked inferred.
    """
    haystack = text or ""

    for city_key in _CITY_ALIASES:
        if _contains_term(haystack, city_key):
            city, country, lat, lon = _CITY_BY_NAME[city_key]
            return LocationGuess(
                lat=lat,
                lon=lon,
                country=country,
                place=city,
                inferred=False,
            )

    # Longest country alias first, to prefer "South Korea" over "Korea".
    for alias in sorted(_COUNTRY_ALIASES, key=len, reverse=True):
        if len(alias) <= 3 and alias not in {"usa", "uae"}:
            continue
        if _contains_term(haystack, alias):
            guess = _country_guess(alias)
            if guess:
                return guess

    if country_hint:
        hint_guess = _country_guess(country_hint)
        if hint_guess:
            return hint_guess

    if fallback is None:
        return None
    if isinstance(fallback, tuple) and len(fallback) >= 3:
        lat, lon, country = fallback[0], fallback[1], fallback[2]
        return LocationGuess(
            lat=float(lat),
            lon=float(lon),
            country=str(country or ""),
            place="Sede da empresa",
            inferred=True,
        )
    lat = getattr(fallback, "hq_lat", None)
    lon = getattr(fallback, "hq_lon", None)
    if lat is None or lon is None:
        return None
    return LocationGuess(
        lat=float(lat),
        lon=float(lon),
        country=str(getattr(fallback, "hq_country", "") or ""),
        place="Sede da empresa",
        inferred=True,
    )
