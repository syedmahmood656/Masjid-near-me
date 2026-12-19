from urllib.parse import urlencode

from app.schemas import Directions


def directions_urls(lat: float, lng: float) -> Directions:
    """Ready-made navigation links to a destination (the origin is chosen by the map app)."""
    dest = f"{lat:.6f},{lng:.6f}"
    return Directions(
        google=f"https://www.google.com/maps/dir/?{urlencode({'api': 1, 'destination': dest})}",
        apple=f"https://maps.apple.com/?{urlencode({'daddr': dest})}",
        osm=f"https://www.openstreetmap.org/directions?{urlencode({'engine': 'fossgis_osrm_car', 'route': ';' + dest})}",
    )
