"""Regressions: offer filters, group budgets, write-route origin checks."""
import http.client, json, threading, unittest
from unittest.mock import MagicMock, patch
from .catalog import build_catalog
from .search import search_catalog
from .test_gateway import offers


class RoomPlanSearchTests(unittest.TestCase):
    def setUp(self):
        self.catalog = build_catalog(offers(), 'test', fee_facts=[], overrides=[])

    def query(self, privacy=('private', 'shared', 'shared'), **kw):
        q = dict(members=[{'id': str(i), 'privacy': p} for i, p in enumerate(privacy)], period='month',
                 buildingId='gateway', includePossible=True, split={'method': 'provider'})
        q.update(kw)
        return q

    def test_empty_offer_list_matches_nothing(self):
        self.assertGreater(search_catalog(self.catalog, self.query())['matchedConfigurations'], 0)
        self.assertEqual(search_catalog(self.catalog, self.query(offerIds=[]))['matchedConfigurations'], 0)
        self.assertEqual(search_catalog(self.catalog, self.query(offerIds=['nope']))['matchedConfigurations'], 0)

    def test_group_cap_checks_combined_rent(self):
        # Private 2,207 + two shared beds at 1,107 = 4,421 for the group.
        fits = search_catalog(self.catalog, self.query(groupRentBudgetCents=442100))
        self.assertEqual(fits['results'][0]['rent']['fullRentLowCents'], 442100)
        over = search_catalog(self.catalog, self.query(groupRentBudgetCents=442099))
        self.assertEqual(over['matchedConfigurations'], 0)
        self.assertIn('group_budget_exceeded', over['rejections'])

    def test_group_cap_is_independent_of_member_caps(self):
        members = [{'id': '0', 'privacy': 'private', 'rentBudgetCents': 230000},
                   {'id': '1', 'privacy': 'shared', 'rentBudgetCents': 230000},
                   {'id': '2', 'privacy': 'shared', 'rentBudgetCents': 230000}]
        self.assertGreater(search_catalog(self.catalog, self.query(members=members))['matchedConfigurations'], 0)
        over = search_catalog(self.catalog, self.query(members=members, groupRentBudgetCents=400000))
        self.assertEqual(over['matchedConfigurations'], 0)

    def test_group_cap_is_validated(self):
        with self.assertRaises(ValueError):
            search_catalog(self.catalog, self.query(groupRentBudgetCents='4000'))


class WriteRouteOriginTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from server import H, Server

        class Quiet(H):
            def log_message(self, *a): pass

        cls.server = Server(('127.0.0.1', 0), Quiet)
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown(); cls.server.server_close(); cls.thread.join(timeout=2)

    def post(self, path, headers, body=b'{}'):
        c = http.client.HTTPConnection('127.0.0.1', self.server.server_port, timeout=10)
        try:
            c.request('POST', path, body=body, headers=headers)
            r = c.getresponse(); r.read(); return r.status
        finally:
            c.close()

    def own(self, **extra):
        return {'Origin': 'http://localhost:%d' % self.server.server_port, 'Host': 'localhost:%d' % self.server.server_port,
                'X-Requested-With': 'HousingSearch', **extra}

    def test_foreign_or_headerless_requests_never_write(self):
        bad = [{'Origin': 'http://evil.example', 'Content-Type': 'text/plain', 'X-Requested-With': 'HousingSearch'},
               {'Origin': 'http://localhost:%d' % self.server.server_port, 'Content-Type': 'text/plain'},
               {},
               # DNS rebinding: Host and Origin agree, but the name is not loopback.
               {'Origin': 'http://evil.example:%d' % self.server.server_port, 'Host': 'evil.example:%d' % self.server.server_port,
                'X-Requested-With': 'HousingSearch'}]
        with patch('server.subprocess.Popen') as ran:
            for headers in bad:
                self.assertEqual(self.post('/api/refresh', headers), 403, headers)
            ran.assert_not_called()

    def test_own_page_can_refresh(self):
        done = MagicMock(stdout=[], returncode=0)
        with patch('server.refresh_running', return_value=False), patch('server.subprocess.Popen', return_value=done) as ran:
            self.assertEqual(self.post('/api/refresh', self.own()), 200)
            ran.assert_called_once()


if __name__ == '__main__':
    unittest.main()
