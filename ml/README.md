# Rent model

Estimates the monthly rent of places that don't post one. Three model families compete for each job, and buildings the models never saw decide how good the winner is.

## Results

Trained on November 5, 2026, on the private version's data. The main score is the median error on buildings kept out of training and tuning.

| Model | Tested on | Same layout's median rent | Model alone | Model + other rents in the building |
| --- | --- | --- | --- | --- |
| Listings | 313 rents, 39 buildings | 10.4% | 8.4% | **6.6%** |
| Buildings with no listing | 182 rents, 71 buildings | 15.5% | 12.1% | **7.3%** |

With the building correction, 91% of listing estimates and 85% of building estimates were within 20% of the posted rent.

## How it works

1. `observations.py` cleans the rents. It drops prices with an unclear basis and collapses repeated snapshots of the same unit. The full run kept 3,302 of 8,779 observations.
2. `build_dataset.py` builds features from size, location, parcel records, permits, nearby crime, move-in season and amenities. A monthly Zillow index brings older rents to today's level.
3. `train.py` sets aside 20% of buildings, then tunes LightGBM, CatBoost and XGBoost with Optuna, 200 trials each. All units in a building stay in the same fold. LightGBM won both jobs.
4. The building correction nudges each estimate using other known rents at the same address. Its strength is chosen on the training folds.
5. `predict.py` writes each estimate with a range and the features that moved it most.

Listing descriptions are not used as text features because they can contain the rent.

## Known limits

- **Old rents don't predict new ones well.** `time_holdout.py` trains on older rents and tests on November 2026. With rents from before November 2023, the listing model missed by 14.1% and a simple median by 13.7%. For buildings it was 17.8% against 15.1%.
- **The listing ranges are too narrow.** Ranges meant to cover 80% of rents covered 58.5% for listings and 77.5% for buildings.
- **Shared bedrooms are unreliable.** The listing model's median error on them was 49.5%, on only 13 rents.
- **The 6.6% depends on neighbors.** Almost every tested listing was in a building with another known rent.

## What is missing here

The model was trained on private data. The trained model and its estimates are not published yet, pending a review of data sources and usage rights. The results above can't be reproduced from this repository, and the app here uses estimates from similar posted rents instead of the model.

The code does run on the published facts. `./train.sh --data-only` builds a cleaned dataset from them. `./train.sh` runs everything and needs a Mac, [uv](https://docs.astral.sh/uv/) and a long wait; the full run has not been tested on the public data yet.
