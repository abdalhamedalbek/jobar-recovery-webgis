# Reconstruction Priorities in Jobar and Eastern Ghouta, Syria

[Open the interactive WebGIS](https://abdalhamedalbek.github.io/jobar-recovery-webgis/)  ·  [GitHub repository](https://github.com/abdalhamedalbek/jobar-recovery-webgis)  ·  [Zenodo DOI 10.5281/zenodo.25463950](https://doi.org/10.5281/zenodo.25463950)

**Where should field teams assess reconstruction needs first?** This map compares nine areas around Jobar in the Damascus region. It combines recorded damage, estimated population and road access to health care. Move the coverage slider to see which places enter the plan as more land can be considered.

## Geographic Information Systems project

**Course instructor** — Dr.Öğr.Üyesi SOHAIB K M ABUJAYYAB

- ABDALHAMID ALBEIK
- ABDULRAHMAN MAEEN AL-HABBARI
- SAMI QURABI

## Getting started

Open the live map or download this repository, extract it and open [docs/index.html](docs/index.html) in a browser. The map loads its data locally. It needs no API key, GIS license or web server.

## A short demonstration in Jobar

1. Select **Jobar** in the area menu. Turn on **Damage points**, **Population** and **Health access** to compare the source layers. **Data preparation** marks missing population pixels in violet.
2. Choose **Reconstruction priority**, **100 m** and **2D**. Select a cell to inspect how the three indicators contribute to its score.
3. Open **Priority check** to see how often that cell stayed in the highest-ranked 20% when the weights changed.
4. Switch to **Coverage scenarios**. Compare 10%, 30% and 50%. The violet outlines show newly included cells. Switch to **250 m** to see how changing the grid affects the result.

For example, Jobar cell **G100_R062_C014** contains one severe damage observation, about **149** estimated residents and a **5.03 km** route to mapped health care. It scored **34.0/100** and stayed in the top fifth in all 1,000 weight tests. Its cumulative area threshold is **23.51%**, so it enters the selection as the slider moves from **23% to 24%**. The priority test ranks scored cells, while the slider accumulates the area of eligible damaged cells.

## What the analysis found

| Measure | 100 m grid | 250 m grid |
| --- | ---: | ---: |
| Study cells | 3,655 | 572 |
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
| [docs/](docs/) | Interactive map, controls, 3D renderer, stylesheet and three local map data files. |
| [Code/Python/](Code/Python/) | ArcPy analysis scripts, grid comparison, exports and a Python 3 packager. |
| [tools/verify_results.py](tools/verify_results.py) | Checks exported totals, score contributions, ranks and cumulative coverage. |
| [tools/translate_districts.py](tools/translate_districts.py) | Converts district labels in a fresh ArcMap export to the English labels used by the map. |

From the repository root, run these commands with Python 3.9 or later. They use the standard library.

    python tools/verify_results.py
    python Code/Python/package_local.py docs WebGIS_Jobar_EN.html

The second command creates a single HTML file for an offline presentation. The checks verify the exported values and their internal consistency. They do not repeat the GIS analysis.

## Scope and sources

The public release contains the web application, processed map data and analysis code. The full desktop ArcMap workspace and original downloads are outside this release. Rebuilding the spatial outputs requires ArcGIS Desktop with ArcPy, NumPy and the prepared geodatabase. Some scripts also require staging workspaces or layer templates. Rebuilding the basemap requires the original OpenStreetMap GeoPackage. Work on a separate copy when rerunning GIS operations.

See [Data sources and terms of use](DATA_SOURCES.md) for UNITAR–UNOSAT, WorldPop, OpenStreetMap and Wikimapia credits.

## Suggested citation

Albeik, A., Al-Habbari, A. M., & Qurabi, S. (2026). *Reconstruction Priorities in Jobar and Eastern Ghouta, Syria* (v1.0.0) [Interactive WebGIS and analysis code]. Zenodo. https://doi.org/10.5281/zenodo.25463950
