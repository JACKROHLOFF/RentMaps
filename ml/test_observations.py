"""Contract tests for cleaning, including the sparse-utilities and repeated-unit failure modes."""
import math
import unittest
import pandas as pd
from observations import metadata, observation_date, exclusion_reason, finalize, training_mask
from train import feature_list, Data, apply_corr, corr_table
import numpy as np

class ObservationsTest(unittest.TestCase):
    def raw(self, **kw):
        r = dict(id='a', address='742 W 27th St #24, Los Angeles, CA', apn='p', rent=4500,
                 priceBasis='unit', beds=2, source='appfolio', checkedAt='2024-03-02T10:00:00')
        return dict(r, **kw)

    def row(self, id='a', date='2024-03-02', rent=4500, kind='history', **kw):
        raw=self.raw(id=id,rent=rent,checkedAt=date,**kw)
        return dict(_id=id,_kind=kind,_basis='unit',_rent=rent,_y=math.log(rent),_w=1,
                    **metadata(raw))

    def test_rebuild_never_refreshes_dates(self):
        m=metadata(self.raw())
        self.assertEqual(m['_obs'],'2024-03')
        self.assertEqual(m['_observed_at'],'2024-03-02T10:00:00')

    def test_retrieval_precedes_audit_and_movein(self):
        r=self.raw(sourceVerification={'sourceFetchedAt':'2023-02-01','auditAt':'2026-11-05'},available='2027-08-01')
        self.assertEqual(observation_date(r)[0],'2023-02-01')

    def test_estimate_date_is_not_price_observation(self):
        r=self.raw(priceFacts={'evidence':'estimate','observedAt':'2026-11-05'})
        self.assertEqual(observation_date(r)[0],'2024-03-02T10:00:00')
        self.assertEqual(exclusion_reason(r),'not_observed_rent')

    def test_unknown_date_is_not_today(self):
        r=self.raw(checkedAt=None,available='2027-08-01')
        self.assertEqual(observation_date(r),(None,'unknown'))
        self.assertEqual(exclusion_reason(r),'')

    def test_month_precision_survives(self):
        m=metadata(self.raw(checkedAt=None), '2022-04')
        self.assertEqual(m['_observed_at'],'2022-04')

    def test_missing_utilities_and_sharing_are_eligible(self):
        r=self.raw(utilitiesIncluded=None,sharingCount=None)
        self.assertEqual(exclusion_reason(r),'')
        self.assertTrue(finalize(pd.DataFrame([self.row(utilitiesIncluded=None)]))['_train'].iloc[0])

    def test_expired_price_is_historical_evidence(self):
        r=self.raw(priceExpired=True)
        self.assertEqual(exclusion_reason(r),'')
        self.assertEqual(metadata(r)['_market_status'],'expired_or_stale')

    def test_nonmonthly_and_ambiguous_not_numeric_labels(self):
        self.assertEqual(exclusion_reason(self.raw(priceFacts={'period':'semester'})),'nonmonthly_contract')
        self.assertEqual(exclusion_reason(self.raw(priceBasisUnconfirmed=True)),'unconfirmed_price_basis')

    def test_catalog_and_estimates_not_market_rents(self):
        self.assertTrue(exclusion_reason(self.raw(catalogRate={'amount':4500})))
        self.assertTrue(exclusion_reason(self.raw(recordType='property')))

    def test_cross_source_unit_identity(self):
        a=metadata(self.raw())
        b=metadata(self.raw(id='b',source='buildium',address='742 West 27th Street Apt 24, Los Angeles, CA'))
        self.assertEqual(a['_unit'],b['_unit'])
        self.assertEqual(a['_offer'],b['_offer'])

    def test_different_units_and_unknown_units_never_merged(self):
        self.assertNotEqual(metadata(self.raw())['_unit'], metadata(self.raw(address='742 W 27th St #25'))['_unit'])
        a=metadata(self.raw(address='742 W 27th St',id='a'))
        b=metadata(self.raw(address='742 W 27th St',id='b'))
        self.assertNotEqual(a['_unit'],b['_unit'])

    def test_spaces_in_same_unit_not_collapsed(self):
        a=metadata(self.raw(priceBasis='room',sourceId='bedroom-a'))
        b=metadata(self.raw(priceBasis='room',sourceId='bedroom-b'))
        self.assertEqual(a['_unit'],b['_unit'])
        self.assertNotEqual(a['_offer'],b['_offer'])

    def test_unique_source_url_alias_connects_an_old_snapshot(self):
        current=metadata(self.raw(priceBasis='room',sourceId='room-a'))
        historical=metadata(self.raw(id='old',priceBasis='room',sourceId=None,address='742 W 27th St'),alias=current)
        self.assertEqual(current['_unit'],historical['_unit'])
        self.assertEqual(current['_offer'],historical['_offer'])
        self.assertEqual(historical['_identity_status'],'exact_source_alias')

    def test_missing_bed_count_exclusion_is_explicit(self):
        self.assertEqual(exclusion_reason(self.raw(beds=None)),'missing_bed_count_for_per_bed_target')
        self.assertEqual(exclusion_reason(self.raw(beds=0)),'')

    def test_repeat_snapshots_collapse_but_ids_survive(self):
        rows=[self.row(id='a'), self.row(id='b',date='2024-03-03',kind='current',source='buildium')]
        d=finalize(pd.DataFrame(rows))
        self.assertEqual(len(d),2);self.assertEqual(int(d['_train'].sum()),1)
        self.assertEqual(d.loc[0,'_duplicate_of'],'b')
        self.assertEqual(d.loc[1,'_first_seen'],'2024-03-02')

    def test_real_price_changes_including_return_are_retained(self):
        rows=[self.row(id='a',date='2024-01-01',rent=2000),self.row(id='b',date='2024-02-01',rent=2100),self.row(id='c',date='2024-03-01',rent=2000)]
        d=finalize(pd.DataFrame(rows))
        self.assertTrue(d['_train'].all())
        self.assertAlmostEqual(d['_w'].sum(),1)

    def test_copied_subunit_rejection_reaches_old_snapshot(self):
        a=self.row();b=self.row(id='b',date='2024-03-03',kind='current');b['_why']='subunit_copy'
        d=finalize(pd.DataFrame([a,b]));self.assertFalse(d['_train'].any())

    def test_rare_valid_extremes_are_not_globally_trimmed(self):
        d=finalize(pd.DataFrame([self.row(id='rare',rent=25000)]))
        self.assertTrue(d['_train'].iloc[0])

    def test_suspect_rentcast_basis_is_reviewed_not_relabelled(self):
        r=self.raw(src='rentcast',source=None,beds=7,rent=750)
        self.assertEqual(exclusion_reason(r),'rentcast_unit_room_basis_requires_review')
        self.assertEqual(r['priceBasis'],'unit')
        r['priceBasisVerified']=True
        self.assertEqual(exclusion_reason(r),'')

    def test_training_profiles_share_one_eligibility_mask(self):
        d=finalize(pd.DataFrame([self.row()]))
        self.assertEqual(training_mask(d,'building').tolist(),training_mask(d,'listing').tolist())

    def test_legacy_embeddings_cannot_reenter_via_cached_columns(self):
        d=pd.DataFrame(columns=['beds','utilities','t0','i23','img_quality','_rent'])
        self.assertEqual(feature_list(d,'listing'),['beds','utilities','op_pref'])

    def test_same_physical_unit_does_not_correct_itself(self):
        tabs=corr_table(np.array(['p','p']),np.array(['unit:p:24','unit:p:25']),np.array([1.,2.]),np.ones(2))
        c,n=apply_corr(tabs,np.array(['p']),np.array(['unit:p:24']),1)
        self.assertEqual(n.tolist(),[1]);self.assertEqual(c.tolist(),[1.])

if __name__=='__main__': unittest.main()
