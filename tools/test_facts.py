"""The published dataset holds facts and links only: no photos, descriptions, contact details or unlisted fields."""
import json, re, sys, unittest
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]; sys.path.insert(0, str(ROOT))
import facts
DATA = ROOT / 'public/data'
IMAGE = re.compile(r'https?://\S+\.(?:jpe?g|png|webp|gif)\b', re.I)

def strings(value, key=''):
    if isinstance(value, dict):
        for k, v in value.items(): yield from strings(v, k)
    elif isinstance(value, list):
        for v in value: yield from strings(v, key)
    elif isinstance(value, str): yield key, value

class FactsTests(unittest.TestCase):
    def test_scraped_text_and_media_are_dropped(self):
        row = dict(id='a', source='test', address='1 Main St', rent=900, headline='WOW! Best rooms', propertyName='Main House',
            description='Sunny in-unit laundry and a rooftop. Call 213-555-0100 or me@example.com', photos=['https://x.com/a.jpg'],
            floorplanImages=['https://x.com/p.png'], rentText='Call 213-555-0100', newScrapedField='secret',
            occupancy={'quotes': ['Up to 4 students']}, tours=[{'type': 'Video', 'url': '$undefined'}])
        out = facts.listing(row)
        self.assertEqual((out['headline'], out['rentText'], out['tours']), ('Main House', 'Not posted', []))
        self.assertTrue(out['amenityFlags']['laundry'] and out['hasFloorplan']); self.assertEqual(out['features'], ['rooftop'])
        self.assertNotIn('quotes', out['occupancy'])
        for text in ('Sunny', '555', '.jpg', '.png', 'secret', 'example.com'): self.assertNotIn(text, json.dumps(out))
        self.assertEqual(facts.listing(out), out)

    def test_published_files(self):
        for name in ('listings', 'buildings', 'configurations', 'coverage'):
            for key, text in strings(json.loads((DATA / f'{name}.json').read_text())):
                if key not in ('sourceFingerprint', 'sourceId', 'id'):
                    self.assertIsNone(facts.CONTACT.search(re.sub(r'https?://\S+', '', text)), f'{name}.{key}: contact details')
                self.assertIsNone(IMAGE.search(text), f'{name}.{key}: image link')
                self.assertLess(len(text), 330, f'{name}.{key}: long text')
        for r in json.loads((DATA / 'listings.json').read_text())['listings']:
            self.assertLessEqual(set(r), set(facts.LISTING_FIELDS)); self.assertRegex(r['url'], r'^https://')

if __name__ == '__main__': unittest.main()
