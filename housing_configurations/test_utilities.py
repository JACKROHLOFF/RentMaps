"""The utility layer: one state per service, separate from the known total, never silently zero."""
import json, re, unittest
from pathlib import Path
from .search import search_catalog
from .test_configurations import catalog, request, unit
from .test_gateway import offers as gateway_offers
from .utilities import ALLOWANCES, SERVICES, utility_layer

TWO_BED = {s: (v['low'][2] * 100, v['high'][2] * 100) for s, v in ALLOWANCES['services'].items()}


def first(c, **kw):
    out = search_catalog(c, request(**kw))
    return out['results'][0]


def by_service(r):
    return {row['service']: row for row in r['costs']['utilities']['services']}


def set_costs(c, **costs):
    for o in c['offers']:
        o['costs'].update(costs)
    return c


class UtilityLayerTests(unittest.TestCase):
    def test_absent_unless_requested(self):
        r = first(catalog([unit()]))
        self.assertNotIn('utilities', r['costs'])
        self.assertNotIn('estimatedTotalLowCents', r['members'][0])

    def test_allowance_by_bedrooms_split_across_the_whole_unit(self):
        r = first(catalog([unit()]), utilities={'estimate': True})
        u = r['costs']['utilities']
        rows = by_service(r)
        for s in ('electric', 'gas', 'water', 'trash'):
            self.assertEqual(rows[s]['status'], 'allowance')
            self.assertEqual((rows[s]['unitLowCents'], rows[s]['unitHighCents']), TWO_BED[s])
            self.assertEqual(sum(rows[s]['lowCents']), TWO_BED[s][0])  # shares add back exactly
        # No public internet allowance: named as missing, never zero.
        self.assertEqual(rows['internet']['status'], 'not_estimated')
        self.assertEqual(u['missing'], ['internet'])
        self.assertEqual(u['coverage'], 'partial')
        self.assertTrue(u['containsEstimate'])
        self.assertEqual(sum(u['lowCents']), sum(v[0] for v in TWO_BED.values()))

    def test_estimate_never_changes_known_total_or_budget_decision(self):
        plain = first(catalog([unit()]))
        est = first(catalog([unit()]), utilities={'estimate': True})
        for a, b in zip(plain['members'], est['members']):
            self.assertEqual(a['knownTotalLowCents'], b['knownTotalLowCents'])
            self.assertEqual(a['budgetStatus'], b['budgetStatus'])
            self.assertEqual(b['estimatedTotalLowCents'], b['knownTotalLowCents'] + b['utilitiesLowCents'])
        self.assertEqual(plain['costs']['low'], est['costs']['low'])

    def test_user_amounts_replace_allowance_and_complete_coverage(self):
        r = first(catalog([unit()]), utilities={'unitMonthlyCents': {'electric': 9000, 'internet': 4000}})
        rows = by_service(r)
        self.assertEqual(rows['electric']['status'], 'user')
        self.assertEqual(rows['electric']['unitLowCents'], 9000)
        self.assertEqual(sum(rows['internet']['lowCents']), 4000)
        self.assertEqual(rows['gas']['status'], 'allowance')
        self.assertEqual(r['costs']['utilities']['coverage'], 'complete')

    def test_estimate_off_leaves_unanswered_services_missing(self):
        r = first(catalog([unit()]), utilities={'estimate': False, 'unitMonthlyCents': {'internet': 4000}})
        self.assertEqual(r['costs']['utilities']['missing'], ['electric', 'gas', 'water', 'trash'])

    def test_included_services_add_nothing_even_with_user_amount(self):
        c = set_costs(catalog([unit()]), includedUtilities=['water', 'sewer', 'trash'])
        r = first(c, utilities={'unitMonthlyCents': {'water': 20000}})
        rows = by_service(r)
        self.assertEqual(rows['water']['status'], 'included')
        self.assertEqual(rows['trash']['status'], 'included')
        self.assertNotIn('lowCents', rows['water'])
        self.assertEqual(sum(r['costs']['utilities']['lowCents']),
                         TWO_BED['electric'][0] + TWO_BED['gas'][0])

    def test_package_charge_is_not_estimated_again(self):
        c = catalog([unit()])
        for o in c['offers']:
            o['costs']['charges'].append({'id': 'utilities', 'lowCents': 10000, 'highCents': 10000,
                'doubleOccupancyCents': None, 'basis': 'person', 'period': 'month',
                'treatment': 'required_recurring', 'sourceUrl': 'https://example.com/fees'})
        r = first(c, utilities={'estimate': True})
        rows = by_service(r)
        for s in ('electric', 'gas', 'water', 'trash'):
            self.assertEqual(rows[s]['status'], 'package')
            self.assertFalse(rows[s]['coverageConfirmed'])
        self.assertEqual(r['costs']['utilities']['lowCents'], [0, 0, 0])
        self.assertEqual(r['members'][0]['knownTotalLowCents'] - r['members'][0]['rentLowCents'], 10000)
        self.assertEqual(r['costs']['utilities']['missing'], ['internet'])

    def test_rooms_in_a_larger_unit_carry_one_bedroom_share(self):
        c = catalog(gateway_offers())
        q = dict(members=[{'id': 'a', 'privacy': 'shared'}, {'id': 'b', 'privacy': 'shared'}], period='month',
                 buildingId='gateway', includePossible=True, split={'method': 'provider'}, layout=[2],
                 utilities={'estimate': True})
        r = search_catalog(c, q)['results'][0]
        self.assertEqual(r['scope'], 'room')
        u = r['costs']['utilities']
        self.assertEqual(u['split'], 'per_bedroom_then_room_occupants')
        # One of two bedrooms: half the unit's electric bill, split between the two roommates.
        self.assertEqual(sum(by_service(r)['electric']['lowCents']), TWO_BED['electric'][0] // 2)

    def test_semester_bills_are_not_converted(self):
        c = set_costs(catalog([unit()]), includedUtilities=['electricity', 'gas', 'water'])
        config = next(x for x in c['configurations'] if x['pattern'] == [1, 2])
        offers = {o['id']: o for o in c['offers']}
        members = request()['members']
        u = utility_layer(config, offers, [['solo'], ['a', 'b']], members,
                          {'period': 'semester', 'utilities': {'unitMonthlyCents': {'trash': 5000}}})
        rows = {row['service']: row for row in u['services']}
        self.assertEqual(rows['electric']['status'], 'included')
        self.assertEqual(rows['trash']['status'], 'not_estimated')  # a monthly amount is not a semester amount
        self.assertEqual(rows['trash']['reason'], 'monthly_bills_not_converted_to_semester')
        self.assertEqual(u['lowCents'], [0, 0, 0])
        self.assertEqual(u['missing'], ['trash', 'internet'])

    def test_estimated_budget_status_is_informational(self):
        q = request(utilities={'unitMonthlyCents': {s: 1000 for s in SERVICES}})
        q['members'][0]['totalBudgetCents'] = 210000 + 3000  # private room rent + 1/3 of $50 is ~$16.67
        r = search_catalog(catalog([unit()]), dict(q, includeUnknownPrices=True))['results'][0]
        self.assertEqual(r['members'][0]['estimatedBudgetStatus'], 'within_estimate')
        q['members'][0]['totalBudgetCents'] = 210000 + 1000
        r = search_catalog(catalog([unit()]), dict(q, includeUnknownPrices=True))['results'][0]
        self.assertEqual(r['members'][0]['estimatedBudgetStatus'], 'over_budget')

    def test_validation(self):
        c = catalog([unit()])
        for bad in [{'unitMonthlyCents': {'cable': 100}}, {'unitMonthlyCents': {'gas': -1}},
                    {'unitMonthlyCents': {'gas': 1.5}}, {'estimate': 'yes'}, {'other': 1}, []]:
            with self.assertRaises(ValueError):
                search_catalog(c, request(utilities=bad))
        with self.assertRaises(ValueError):
            search_catalog(c, request(utilities={}, additionalCostsByMemberCents={'solo': 0, 'a': 0, 'b': 0}))

    def test_browser_allowance_table_matches(self):
        js = (Path(__file__).resolve().parents[1] / 'public/modules/utilities.js').read_text()
        block = re.search(r'const ALLOWANCE = (\{.*?\n\});', js, re.S).group(1)
        table = json.loads(re.sub(r'(\w+):', r'"\1":', block).replace(',\n}', '\n}').replace(',\n  }', '\n  }'))
        self.assertEqual(table, ALLOWANCES['services'])


if __name__ == '__main__':
    unittest.main()
