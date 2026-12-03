"""Distances, a place grid and point-in-boundary tests, without extra libraries."""
import math
from collections import defaultdict

EARTH = 6371000


def distance(lat1, lon1, lat2, lon2):
    """Straight line distance in metres, the same formula as the app."""
    dlon = lon2 - lon1
    if abs(dlon) > 180:  # across the date line the short way
        dlon -= math.copysign(360, dlon)
    x = math.radians(dlon) * math.cos(math.radians((lat1 + lat2) / 2))
    y = math.radians(lat2 - lat1)
    return int(math.floor(math.sqrt(x * x + y * y) * EARTH + 0.5))


class Grid:
    """Items in cells of STEP degrees, to find those near a point quickly."""
    STEP = 0.05
    COLUMNS = int(round(360 / STEP))

    def __init__(self):
        self.cells = defaultdict(list)

    def add(self, lat, lon, item):
        self.cells[math.floor(lat / self.STEP), math.floor(lon / self.STEP) % self.COLUMNS].append(item)

    def near(self, lat, lon, radius):
        """A superset of the items within `radius` metres."""
        dlat = radius / 111000
        dlon = min(180.0, dlat / max(0.02, math.cos(math.radians(min(89.0, abs(lat) + dlat)))))
        rows = range(math.floor((lat - dlat) / self.STEP), math.floor((lat + dlat) / self.STEP) + 1)
        first = math.floor((lon - dlon) / self.STEP)
        last = math.floor((lon + dlon) / self.STEP)
        columns = sorted({column % self.COLUMNS for column in range(first, last + 1)})
        for row in rows:
            for column in columns:
                yield from self.cells.get((row, column), ())


class Area:
    """A boundary given as loose line segments. Even-odd rule, so outer and inner ways need no ordering."""
    BAND = 0.05

    def __init__(self, lines):
        """`lines`: lists of (node id, lat, lon). Raises ValueError when the lines do not close."""
        ends = defaultdict(int)
        segments = []
        for line in lines:
            for a, b in zip(line, line[1:]):
                ends[a[0]] += 1
                ends[b[0]] += 1
                segments.append((a[1], a[2], b[1], b[2]))
        if not segments:
            raise ValueError('boundary has no lines')
        loose = sum(1 for count in ends.values() if count % 2)
        if loose:
            raise ValueError(f'boundary is not closed ({loose} loose ends)')
        lons = [s[1] for s in segments]
        # A boundary spanning more than half the globe crosses the date line: count its longitudes from 0 to 360.
        self.wrap = max(lons) - min(lons) > 180
        if self.wrap:
            segments = [(a, b % 360, c, d % 360) for a, b, c, d in segments]
        self.south = min(min(s[0], s[2]) for s in segments)
        self.north = max(max(s[0], s[2]) for s in segments)
        self.west = min(min(s[1], s[3]) for s in segments)
        self.east = max(max(s[1], s[3]) for s in segments)
        self.bands = defaultdict(list)
        for segment in segments:
            low, high = sorted((segment[0], segment[2]))
            for band in range(math.floor(low / self.BAND), math.floor(high / self.BAND) + 1):
                self.bands[band].append(segment)

    def contains(self, lat, lon):
        if self.wrap:
            lon %= 360
        if not (self.south <= lat <= self.north and self.west <= lon <= self.east):
            return False
        inside = False
        for lat1, lon1, lat2, lon2 in self.bands.get(math.floor(lat / self.BAND), ()):
            if (lat1 > lat) != (lat2 > lat) and lon < lon1 + (lat - lat1) / (lat2 - lat1) * (lon2 - lon1):
                inside = not inside
        return inside


class Union:
    """Several areas taken as one."""

    def __init__(self, areas):
        self.areas = list(areas)

    def contains(self, lat, lon):
        return any(area.contains(lat, lon) for area in self.areas)
