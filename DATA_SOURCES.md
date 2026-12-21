# Data sources and terms of use

These credits describe the layers used for the public map. The team processed them for a course project. The providers have not validated the resulting priority rankings.

| Layer | Source and processing |
| --- | --- |
| Damage observations | [UNITAR–UNOSAT, Syria damage assessment, product 1132](https://unosat.org/products/1132). The team selected the Damascus study area and counted the mapped damage observations by class. The [2016 companion map](https://unosat.org/static/unosat_filesystem/1132/UNOSAT_A3_Damascus_Damage_Points_20160402.pdf) credits UNITAR–UNOSAT and specifies [CC BY-NC 3.0](https://creativecommons.org/licenses/by-nc/3.0/). The observations were awaiting field validation. |
| Population | [Bondarenko et al. (2025), WorldPop, University of Southampton](https://doi.org/10.5258/SOTON/WP00839). Constrained population count, Syria 2025, R2025A v1, [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). The team aligned the raster to the study grid and aggregated population by overlap at 250 m. |
| Roads, services and background | [© OpenStreetMap contributors](https://www.openstreetmap.org/copyright), via [Geofabrik, Syria](https://download.geofabrik.de/asia/syria.html). The team clipped the road network, selected mapped hospitals and clinics, and simplified the basemap. The OSM-derived database is available under [ODbL 1.0](https://opendatacommons.org/licenses/odbl/1-0/) in the [basemap export](docs/basemap-data.js) and [service export](docs/services-data.js). |
| Study boundaries | The original neighborhood attributes credit [Wikimapia.org](https://wikimapia.org/). The team selected nine polygons and projected them into UTM zone 37N. These are study boundaries. See the [Wikimapia terms](https://wikimapia.org/terms_reference.html). |

## Service markers and routes

The service export uses 98 point records and 158 area records. It places one marker inside each service area and skips five duplicate health areas using the [same site checks as the road analysis](Code/Python/build_health_access_indicator.py). The 251 remaining records include 38 service types. One location can have more than one service type. These counts describe mapped records and cannot confirm current operations.

Each available route links a cell to its stored hospital or clinic ID on the 100 m or 250 m grid. The display may offset nearby symbols for readability. A short leader points back to the recorded location. Display offsets and service filters do not change routing.

## Terms

Each source retains its own terms. The authors reserve rights in their original code and text. Public access permits inspection of the project. It does not confer a single license covering every dataset. No satellite imagery is bundled with the web application.
