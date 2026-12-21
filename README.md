# Reconstruction Priorities in Jobar and Eastern Ghouta, Syria

[Open the interactive WebGIS](https://abdalhamedalbek.github.io/jobar-recovery-webgis/)  ·  [GitHub repository](https://github.com/abdalhamedalbek/jobar-recovery-webgis)  ·  [Zenodo DOI 10.5281/zenodo.25463950](https://doi.org/10.5281/zenodo.25463950)

**Where should field teams assess reconstruction needs first?** This map compares nine areas around Jobar in the Damascus region. It combines recorded damage, estimated population and road access to health care. Move the coverage slider to see which places enter the plan as more land can be considered.

## Geographic Information Systems project

**Supervisor** — Dr.Öğr.Üyesi SOHAIB K M ABUJAYYAB

- ABDALHAMID ALBEIK
- ABDULRAHMAN MAEEN AL-HABBARI
- SAMI QURABI

## Getting started

Open the live map or download this repository, extract it and open [docs/index.html](docs/index.html) in a browser. The map loads its data locally. It needs no API key, GIS license or web server.

## A short demonstration in Jobar

1. Choose **Jobar** in the area menu. Toggle **Damage points** and **Population** to see where damage was recorded and where people are estimated to live. **Data preparation** marks missing population pixels in violet.
2. Turn off **Population** and **Damage points**. Select **Health access** and **100 m**. Click a cell to see the distance along the road network. Zoom out to see the dark ring around its nearest reachable hospital or clinic.
3. Turn on **Services** and choose **Pharmacies**. The green Rx markers show where pharmacies were mapped. The road distance stays the same. Choose **Show all** to restore the other services.
4. Choose **Reconstruction priority**, **100 m** and **2D**. Select a cell to inspect how the three indicators contribute to its score.
5. Open **Priority check** to see how often that cell stayed in the highest-ranked 20% when the weights changed.
6. Switch to **Coverage scenarios**. Compare 10%, 30% and 50%. The violet outlines show newly included cells. Switch to **250 m** to see how changing the grid affects the result.

For example, Jobar cell **G100_R062_C014** contains one severe damage observation, about **149** estimated residents and a **5.03 km** route to mapped health care. It scored **34.0/100** and stayed in the top fifth in all 1,000 weight tests. Its cumulative area threshold is **23.51%**, so it enters the selection as the slider moves from **23% to 24%**. The priority test ranks scored cells, while the slider accumulates the area of eligible damaged cells.

## Reading Damage points

Each dot represents one of 10,458 records from the 2016 UNOSAT assessment. Gold marks **moderate damage**, orange marks **severe damage** and burgundy marks **destroyed**. Select a dot to see its class and source.

Thin white outlines help separate nearby points. When **Damage points** is on, the **Population** and **Health access** fills become lighter. Turning the points off restores the original shading. These display settings leave the grid counts, priority scores and coverage scenarios unchanged.

## Reading Population

Select **Population** to see WorldPop estimates for 2025. Click a 100 × 100 m pixel to read its estimated population. The colors group values for display only. Both priority grids use the original numerical estimates.

| Pixel color | Estimated residents |
| --- | --- |
| Pale cyan | Under 10 |
| Light turquoise | 10 to under 25 |
| Turquoise | 25 to under 50 |
| Sky blue | 50 to under 75 |
| Royal blue | 75 to under 150 |
| Deep purple | 150 or more |
| Gray | No estimate available |

## Reading Health access and Services

![Health access and Services on the 100 m grid. A selected cell in Jobar links to a hospital in Irbin, 5.03 km away by road.](images/health-services.jpg)

**Health access** displays the saved road distances for the selected grid. Blue **H** markers show the eight mapped hospitals and purple **+** markers show the three clinics. The numbers in labels such as *Hospital 6* identify markers on this map. They are not official facility names.

| Cell color | Road distance to the nearest reachable hospital or clinic |
| --- | --- |
| Green | Under 750 m |
| Yellow | 750 m to under 1.5 km |
| Orange | 1.5 km to under 3 km |
| Red | 3 km or more |
| Gray | Distance unavailable. The cell has no priority score. |

When **Population** is on, the distance colors move to the cell borders so the population shading remains visible. Use **Layer details** to choose which layer to inspect.

**Services** displays 251 OpenStreetMap records across 38 service types. Filter by group, use the menu for a single type, or select **Pharmacies** for the eight pharmacy records. Hover over or tap a marker to see its type and area. Turn off **Health access** to view pharmacies alone. With Health access on, hospitals and clinics remain visible.

Only hospitals and clinics contribute to the access indicator. The other services provide context. Changing a filter leaves distances, priority scores, rankings and coverage scenarios unchanged.

## What the analysis found

| Measure | 100 m grid | 250 m grid |
| --- | ---: | ---: |
| Study cells | 3,655 | 572 |
| Cells with a road distance | 3,001 | 475 |
| Cells with unavailable road distance | 654 | 97 |
| Cells with all three indicators | 2,932 | 382 |
| Damaged cells without a complete score | 155 | 95 |
| Eligible damaged cells | 1,315 | 274 |
| Total eligible area | 1,300.38 ha | 1,700.08 ha |
| Cells selected at a 30% cap | 395 | 82 |
| Area selected at a 30% cap | 389.63 ha | 504.32 ha |

A larger cell can include more surrounding land when it contains a damage observation. Each grid therefore has its own eligible area. The 30% cap selects whole cells in rank order and can leave a small unused share.

## How the score works

- **Study area.** The team prepared the data in WGS 84 / UTM zone 37N (EPSG 32637) for Duma, Zamalka, Saqba, Qaboun, Mesraba, Madyara, Jobar, Jisreen and Irbin.
- **Damage.** The team counted 2016 assessment records by cell. Colors show the number of observations. A count of zero means no record was assigned. It cannot establish that every building was intact.
- **Population.** The 100 m grid samples WorldPop 2025 at cell centers. The 250 m grid uses area-weighted overlaps with valid pixels. Missing values remain unknown.
- **Health access.** The model measures travel distance from a cell center to a reachable mapped hospital or clinic along the road network, including the connections to the road. Greater distance raises the access-gap indicator.
- **Priority.** The model scales each indicator to the observed range from 0 to 1 within its grid. The displayed score is 100 times the mean of the three scaled indicators. A cell must have all three values to receive a score.
- **Stability.** The model tests 1,000 combinations of weights. Each weight ranges from 15% to 60%, and the three sum to 100%. The map reports how frequently a cell ranks in the top fifth.
- **Coverage.** Scored cells with recorded damage enter in priority order. The slider limits the cumulative share of their area. Estimating a cash budget would require local repair costs.

The inputs describe different years. The ranking can guide a field visit. Current structural safety, road conditions and facility operations require local verification.

## Files and verification

| Location | Contents |
| --- | --- |
| [docs/](docs/) | Interactive map, controls, 3D renderer, stylesheet and four local map data files. |
| [docs/services.js](docs/services.js) | Marker symbols, filters, labels and facility highlighting. |
| [docs/services-data.js](docs/services-data.js) | Service types, local coordinates and the saved destination for each cell with a route. |
| [Code/Python/export_services.py](Code/Python/export_services.py) | Reads the prepared service layers and both health access grids with ArcPy. |
| [Code/Python/](Code/Python/) | ArcPy analysis scripts, grid comparison, exports and a Python 3 packager. |
| [tools/verify_results.py](tools/verify_results.py) | Checks exported totals, score contributions, ranks and cumulative coverage. |
| [tools/translate_districts.py](tools/translate_districts.py) | Converts district labels in a fresh ArcMap export to the English labels used by the map. |

From the repository root, run these commands with Python 3.9 or later. They use the standard library.

    python tools/verify_results.py
    python tools/verify_services.py
    python Code/Python/package_local.py docs WebGIS_Jobar_EN.html

The first two commands verify the exported results and match every available road distance to a mapped hospital or clinic. The last command creates a single HTML file for an offline presentation.

To rebuild just the marker data from the prepared workspace, use the ArcGIS Desktop Python interpreter with ArcPy. Replace the example path with your local geodatabase path.

    python Code/Python/export_services.py "ArcMap/Recovery_Working.gdb" docs/services-data.js

The exporter reads the existing destinations and leaves the analysis layers unchanged.

## Scope and sources

The public release contains the web application, processed map data and analysis code. The full desktop ArcMap workspace and original downloads are outside this release. Rebuilding the spatial outputs requires ArcGIS Desktop with ArcPy, NumPy and the prepared geodatabase. Some scripts also require staging workspaces or layer templates. Rebuilding the basemap requires the original OpenStreetMap GeoPackage. Work on a separate copy when rerunning GIS operations.

See [Data sources and terms of use](DATA_SOURCES.md) for UNITAR–UNOSAT, WorldPop, OpenStreetMap and Wikimapia credits.

## Suggested citation

The DOI identifies the archived v1.0.0 release. The interactive service filters and new distance colors are available on the current GitHub Pages site.

Albeik, A., Al-Habbari, A. M., & Qurabi, S. (2026). *Reconstruction Priorities in Jobar and Eastern Ghouta, Syria* (v1.0.0) [Interactive WebGIS and analysis code]. Zenodo. https://doi.org/10.5281/zenodo.25463950
