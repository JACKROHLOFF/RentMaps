"""A published installment is not a monthly rent."""
import os, sys, unittest
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..'))
from housing_configurations.catalog import rent_quote

class SourceCoverageTests(unittest.TestCase):
    def test_installment_never_becomes_monthly_rent(self):
        row={'publishedRate':{'amount':1107,'period':'installment','basis':'person'},'rent':None}
        self.assertEqual(rent_quote(row),{'lowCents':110700,'highCents':110700,'period':'installment','basis':'person','evidence':'posted_starting'})

if __name__=='__main__':unittest.main()
