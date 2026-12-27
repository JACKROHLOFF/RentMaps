"""robots.txt rules are honoured, including wildcards."""
import os, sys, unittest
sys.path.insert(0, os.path.dirname(__file__))
from net import parse_robots, rules_allow

class RobotsTests(unittest.TestCase):
    def allowed(self, text, path): return rules_allow(parse_robots(text), path)
    def test_full_block(self):
        self.assertFalse(self.allowed('User-agent: *\nDisallow: /', '/listings'))
    def test_empty_disallow_allows_everything(self):
        self.assertTrue(self.allowed('User-agent: *\nDisallow:', '/listings'))
    def test_wildcard_query_rule(self):
        text = 'User-agent: *\nDisallow:/*?format=json'
        self.assertFalse(self.allowed(text, '/plans?format=json')); self.assertTrue(self.allowed(text, '/plans'))
    def test_longest_rule_wins_and_other_agents_are_ignored(self):
        text = 'User-agent: BadBot\nDisallow: /\n\nUser-agent: *\nDisallow: /api/\nAllow: /api/public'
        self.assertTrue(self.allowed(text, '/homes')); self.assertFalse(self.allowed(text, '/api/x')); self.assertTrue(self.allowed(text, '/api/public/1'))
    def test_end_anchor(self):
        self.assertTrue(self.allowed('User-agent: *\nDisallow: /account$', '/accounts'))

if __name__ == '__main__': unittest.main()
