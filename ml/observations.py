"""Single observation contract used by dataset construction, training and inference.
Missing utilities, sharing counts and dates are uncertainty, not invalid rent labels.
No distribution-dependent exclusions are computed before validation splits.
"""
import datetime as dt
import hashlib
import math
import re
from urllib.parse import urlsplit, urlunsplit

SCHEMA = 'structured-observations-v3'


def observation_date(row, fallback=None):
    """A recorded retrieval date; never rebuild time or move-in date."""
    facts = row.get('priceFacts') or {}
    candidates = [(row.get('observedAt'), 'explicit_observation'),
                  (facts.get('observedAt') if facts.get('evidence') not in ('estimate', 'unknown') else None, 'price_observation'),
                  ((row.get('sourceVerification') or {}).get('sourceFetchedAt'), 'source_retrieval'),
                  (row.get('checkedAt'), 'source_check'), (fallback, 'dated_archive')]
    for value, provenance in candidates:
        if not value: continue
        value = str(value)
        try:
            dt.date.fromisoformat(value[:10] if len(value) >= 10 else value[:7] + '-01')
        except ValueError:
            continue
        return value, provenance
    return None, 'unknown'


def normalized_url(url):
    p = urlsplit(url or '')
    return urlunsplit((p.scheme.lower(), p.netloc.lower(), p.path.rstrip('/'), '', ''))


def unit_token(row):
    # Read the full street line: the legacy address parser drops trailing unit IDs.
    for field in ('unitNumber', 'unitLabel'):
        value = row.get(field)
        if isinstance(value, (str, int)) and str(value).strip(): return str(value).lower().strip()
    address = (row.get('address') or '').split(',')[0]
    match = re.search(r'(?:#|\b(?:unit|apt|apartment|suite|ste)\.?\s*)\s*#?\s*([a-z0-9-]+)\b', address, re.I)
    return match[1].lower() if match else None


def street_identity(address):
    address = (address or '').split(',')[0].lower()
    address = re.split(r'#|\b(?:unit|apt|apartment|suite|ste)\b', address)[0]
    for long, short in [('west','w'), ('east','e'), ('north','n'), ('south','s'), ('street','st'), ('avenue','ave'), ('boulevard','blvd')]:
        address = re.sub(r'\b' + long + r'\b', short, address)
    return re.sub(r'\s+', ' ', address.replace('.', '')).strip()


def metadata(row, fallback=None, *, apn=None, alias=None):
    observed, provenance = observation_date(row, fallback)
    unit = unit_token(row)
    parcel = apn or row.get('apn') or row.get('buildingId')
    base = parcel or street_identity(row.get('address'))
    stable = row.get('currentId') or row.get('id') or normalized_url(row.get('url')) or row.get('sourceId')
    physical = f'unit:{base}:{unit}' if unit and base else 'offer:' + str(stable or hashlib.sha256(repr(sorted(row.items())).encode()).hexdigest()[:20])
    if alias and not unit:
        physical = alias['_unit']
    raw_basis = row.get('priceBasis') or ('room' if row.get('isRoom') else 'unit')
    # Separate bedrooms/bed spaces in the same apartment unless an explicit subspace ID exists.
    offer = physical if raw_basis == 'unit' else physical + ':space:' + str(row.get('sourceId') or stable)
    if alias and raw_basis == alias.get('_quoted_basis'):
        offer = alias['_offer']
    rate = row.get('catalogRate') or row.get('publishedRate') or {}
    return {'_obs': (observed or '')[:7], '_observed_at': observed,
            '_observation_date_source': provenance, '_effective_at': row.get('priceEffectiveDate') or rate.get('effectiveDate') or row.get('leaseStart'),
            '_nominal_rent': row.get('rent'), '_quoted_basis': raw_basis,
            '_period': (row.get('priceFacts') or {}).get('period') or rate.get('billingPeriod') or rate.get('period') or 'month',
            '_unit': physical, '_offer': offer, '_identity_status': 'explicit_unit' if unit and base else 'exact_source_alias' if alias else 'source_offer_only',
            '_market_status': 'expired_or_stale' if row.get('priceExpired') or row.get('stale') else 'observed',
            '_rent_definition': row.get('rentDefinition') or 'advertised_rent;concession_treatment_unspecified',
            '_face_rent': row.get('baseRent'), '_recurring_concession': row.get('recurringConcession'),
            '_src': row.get('source') or row.get('src') or '', '_why': exclusion_reason(row)}


def exclusion_reason(row):
    """Hard contract failures only. An expired quote remains useful historical evidence."""
    rent = row.get('rent')
    if not isinstance(rent, (int, float)) or not math.isfinite(rent) or rent <= 0: return 'no_observed_rent'
    if row.get('recordType') == 'property': return 'property_not_unit_quote'
    if row.get('priceBasisUnconfirmed'): return 'unconfirmed_price_basis'
    if row.get('catalogRate') or row.get('publishedRate'): return 'catalog_or_starting_rate_separate_contract'
    facts = row.get('priceFacts') or {}
    if facts.get('evidence') in ('estimate', 'unknown', 'ambiguous_basis'): return 'not_observed_rent'
    if facts.get('basis') == 'unconfirmed': return 'unconfirmed_price_basis'
    basis = row.get('priceBasis') or ('room' if row.get('isRoom') else 'unit')
    if basis not in ('unit', 'room', 'bed', 'person'): return 'unsupported_price_basis'
    if basis == 'unit' and row.get('beds') is None:
        return 'missing_bed_count_for_per_bed_target'
    if row.get('src') == 'rentcast' and row.get('beds', 0) > 10:
        return 'rentcast_bed_count_requires_review'
    if (facts.get('period') or 'month') not in ('month', 'monthly'): return 'nonmonthly_contract'
    if row.get('source') == 'sightmap': return 'hidden_price'
    if (row.get('src') == 'rentcast' and (row.get('beds') or 0) >= 2
            and rent / row['beds'] < 500 and row.get('priceBasisVerified') is not True):
        return 'rentcast_unit_room_basis_requires_review'
    # Older snapshots lack the newer contract annotations; never resurrect quarantined unit/person prices.
    if basis == 'unit' and row.get('source') in ('entrata', 'standard', 'apartments247'):
        from quality import single_occupant
        explicit = re.search(r'entire (?:unit|apartment)|whole unit', str(row.get('sourceId', '')) + ' ' + str(row.get('rentText', '')), re.I)
        if not single_occupant(row) and not explicit: return 'unconfirmed_price_basis'
    if row.get('evidenceStatus') in ('unsigned', 'unverified'): return 'unverified_private_reference'
    return ''


def flag_subunit_copies(df):
    from address import parse
    # one price copied onto every sub-unit of a whole property (2335 Portland St: house, studio and 3BR all $7,500)
    cu = df[(df["_kind"] == "current") & df["_y"].notna() & (df["_basis"] == "unit") & (df["_why"] == "")]
    base = cu["_addr"].map(lambda a: "%s %s" % parse(a)[:2])
    cu = cu[~base.str.startswith("None")]
    for _, g in cu.groupby([cu["_src"], base[cu.index], cu["_rent"]]):
        whole = g[~g["_addr"].map(lambda a: bool(re.search(r"#|\b(?:unit|apt|apartment|suite|ste)\b", str(a).split(",")[0], re.I)))]  # property row (no unit designator)
        if len(whole) and g["beds"].nunique() > 1 and whole["beds"].max() == g["beds"].max():
            df.loc[g.index[(g["beds"] < g["beds"].max()) & ~g.index.isin(whole.index)], "_why"] = "subunit_copy"


def finalize(df):
    """Keep every raw row for audit/prediction; mark repeated price runs, don't multiply labels."""
    import pandas as pd
    import numpy as np
    df = df.copy()
    df['_why'] = df['_why'].fillna('').astype(str)
    if {'_src', '_addr', 'beds'}.issubset(df): flag_subunit_copies(df)
    df['_duplicate_of'] = None
    df['_first_seen'] = df['_observed_at']
    df['_last_seen'] = df['_observed_at']
    copied = df.loc[df['_why'].eq('subunit_copy'), ['_offer', '_nominal_rent']]
    copied_keys = set(map(tuple, copied.values))
    if copied_keys:
        copied_mask = np.array([(offer, rent) in copied_keys for offer, rent in zip(df['_offer'], df['_nominal_rent'])])
        df.loc[df['_why'].eq('') & copied_mask, '_why'] = 'subunit_copy'
    valid = df['_y'].notna() & df['_why'].eq('')
    # Exact physical identity only. Parcel + beds + similar price is not sufficient.
    groups = df[valid].groupby(['_offer', '_basis', '_period'], dropna=False, sort=False)
    for _, group in groups:
        group = group.assign(_order=group['_observed_at'].fillna(''), _priority=group['_kind'].map({'history':0,'current':1,'user':2}).fillna(0))
        group = group.sort_values(['_order', '_priority', '_id'], kind='stable')
        # Keep A -> B -> A price changes; collapse only consecutive unchanged amounts/terms.
        runs = (group['_nominal_rent'].ne(group['_nominal_rent'].shift()) |
                group['_effective_at'].fillna('').ne(group['_effective_at'].fillna('').shift())).cumsum()
        for _, run in group.groupby(runs):
            if len(run) < 2: continue
            keep = run.index[-1]; other = run.index[:-1]
            df.loc[other, '_why'] = 'duplicate_observation'
            df.loc[other, '_duplicate_of'] = df.at[keep, '_id']
            dates = sorted(x for x in run['_observed_at'] if isinstance(x, str) and x)
            if dates: df.loc[keep, ['_first_seen', '_last_seen']] = [dates[0], dates[-1]]
    df['_train'] = df['_y'].notna() & df['_why'].eq('')
    # Price changes are retained, while many snapshots of one apartment cannot dominate.
    counts = df.loc[df['_train']].groupby('_unit').size()
    df['_w'] = df['_w'] / df['_unit'].map(counts).fillna(1).clip(lower=1)
    df['_schema'] = SCHEMA
    df['_date_known'] = df['_observed_at'].notna()
    return df


def training_mask(df, profile):
    mask = df['_train'].fillna(False)
    return mask & df['_basis'].eq('unit') if profile == 'building' else mask
