# RentMaps

A map of student rentals near USC, built to answer one question: what would each of us actually pay?

![Room plan for three people, with 39 places that fit and each person's share](docs/room-plan.jpg)

## What it does

- Shows 1,327 rentals, floor plans and USC room types at 215 places in the USC patrol area, with price, size, walking time and move-in date.
- Finds places for a whole group. Say how many people there are, who wants their own room and what each can pay.
- Compares prices fairly by separating rent per person, per room and per apartment.
- Adds estimated utilities when a listing doesn't include them, and labels every estimate.
- Links each place to the original listing for current availability.

The data is a snapshot from December 26, 2026. Check the listing before you rely on a price.

## Photos and floor plans

My private version shows the listing media beside the price. This public version leaves it out because the photos, plans and descriptions belong to the landlords. Labelled outlines mark where each piece goes.

![Details for one rental, with labelled outlines where its photos and floor plan would be](docs/details.jpg)

| In the full version | Coverage in my private data |
| --- | --- |
| Photo gallery for each place | 39,434 photos across 2,374 listings |
| Floor plans beside the details | 2,772 plans across 2,061 listings |
| Bedroom sizes read from the plan images | 95 listings |

The room sizes come from `scraper/floorplan.py`. Apple Vision reads the text in a plan, then the script matches each room label to the nearest dimensions, such as 12'6" x 11'0", and works out the area.

## Rent model

I trained a model to estimate rents that landlords don't post. LightGBM, CatBoost and XGBoost were each tuned for 200 trials, then scored on buildings they had never seen.

| Median error on unseen buildings | Listings | Buildings with no listing |
| --- | --- | --- |
| Median rent for the same layout | 10.4% | 15.5% |
| Model alone | 8.4% | 12.1% |
| Model + other rents in the building | **6.6%** | **7.3%** |

It is weaker on shared bedrooms and when trained only on old rents. The [model notes](ml/README.md) cover the method, the limits and what is missing. It was trained on private data. The trained model and its estimates are not published yet, pending a review of data sources and usage rights. Until then, the app here estimates from similar posted rents instead.

## How it works

The server uses only Python's standard library. The page is plain JavaScript with no build step.

| Path | Contents |
| --- | --- |
| `public/` | The page and the published data |
| `housing_configurations/` | Matches groups to rooms and splits the rent |
| `scraper/` | Collects listings and matches addresses to county parcels |
| `ml/` | Cleans rents, then trains and tests the rent model |
| `public/vendor/` | A copy of MapLibre, the map library |
| `facts.py` | Decides which fields can be published |
| `data/` | County parcels, USC housing details and fee facts |
| `tools/` | Tests and a command-line room search |

- **The map is one file.** `public/data/map.geojson` holds the streets, parks and buildings around USC. [MapLibre](https://maplibre.org) draws it, so the page never contacts a map service.
- **Facts and links only.** `facts.py` keeps a fixed list of fields. Photos, floor-plan images and landlords' descriptions are not in this repository.
- **Unknown stays unknown.** If a listing doesn't say whether a price is per room or per apartment, it is left out of price comparisons.
- **Estimates stay separate.** In this version they come from posted rents for similar places and never replace a missing price.
- **Sources can say no.** The scraper follows each site's `robots.txt`. Landlords whose terms restrict collection or reuse are left out, so some large buildings are missing.

## Run locally

You need Python 3.9 or newer.

```sh
git clone https://github.com/JACKROHLOFF/RentMaps.git
cd RentMaps
python3 server.py
```

Open http://localhost:8304. There are no keys, accounts or packages to set up, and the map works offline.

To collect current listings, run:

```sh
python3 scraper/refresh.py --skip-universe
```

This replaces the published data in your copy. It waits between requests, so it takes a few minutes. To update the background map, run `python3 scraper/build_map.py`.

## Contributing

- Add a landlord in `scraper/adapters/`. Read the site's terms first.
- Change price and group rules in `housing_configurations/`, and the page in `public/modules/`.
- Run the tests before opening a pull request. They need Node.js 20 or newer:

```sh
./run_tests.sh
```

Landlords can [open an issue](https://github.com/JACKROHLOFF/RentMaps/issues) to correct or remove a listing.

---

RentMaps is an independent student project. It is not affiliated with USC, USC Housing or any landlord. The app has no accounts or tracking; saved places stay in your browser. Parcel and address data come from Los Angeles County, housing case records from the City of Los Angeles, and area rent levels from Zillow. The background map and patrol boundary use data © [OpenStreetMap contributors](https://www.openstreetmap.org/copyright), under the Open Database License; the boundary follows USC's published route. Occupancy figures are estimates, not legal limits.
