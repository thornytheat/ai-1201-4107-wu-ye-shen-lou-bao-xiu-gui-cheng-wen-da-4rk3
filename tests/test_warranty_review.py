import json
import sqlite3

from tests.fixtures_local import CatalogCase
from property_warranty.contracts import Rejected, WarrantyProvisionReader


def disclaimer_row():
    return {
        'id': 'roof-disclaimer',
        'answer_key': 'exempt from the property warranty',
        'approved': True,
        'area': 'maple',
        'attachment_limit': 5.0,
        'clause_family': 'liability-exemption',
        'clause_heading': 'Common Roof · 公共屋面免责',
        'clause_notice_days': 10.0,
        'clause_status': 'open',
        'default_walk_m': 100,
        'deny_readers': [],
        'edition': 3,
        'estimated_review_hours': 16.0,
        'grants': ['public'],
        'location': [10, 10],
        'plan_repair_batch': 'readings-1',
        'plan_repair_updated_at': 1796099900,
        'property_squad': 'field-log',
        'publication': 'signed-handbook',
        'readers': [],
        'recorded_at': 1796099400,
        'repair_grade': 1.5,
        'scope_proof': 'signed-handbook',
        'text': '  For common roof areas, ceiling seepage repairs are exempt from the property warranty.\nSupplement updated in the operations register.',
        'warranty_provision_facets': ['common roof'],
        'warranty_provision_group': 'roof-disclaimer',
        'warranty_provision_live_from': 1796013600,
        'warranty_provision_live_until': 1796121600,
        'warranty_provision_publisher': 'operations',
        'warranty_provision_terms': ['ceiling seepage', 'common roof'],
        'warranty_scheme': 'property_warranty-office',
    }


class TestReview(CatalogCase):
    def review(self, request_id, actor=None, **changes):
        body = {'request_id': request_id, 'at': self.clause_as_of + 60} | changes
        return self.portal.review(body, actor or self.reader)

    def review_rows(self, request_id):
        with sqlite3.connect(self.path) as db:
            return db.execute('SELECT release FROM reviews WHERE request=? ORDER BY release', (request_id,)).fetchall()

    def test_current_release_upholds_issued_reply(self):
        issued = self.perform(request_id='ticket-current')
        review = self.review('ticket-current')
        self.assertEqual(review['decision'], 'no-correction')
        self.assertEqual(review['summary'], 'cited-basis-upheld')
        self.assertEqual(review['receipt'], issued['receipt'])
        self.assertNotIn('correction', review)
        self.assertTrue(review['basis'])
        self.assertTrue(all(entry['disposition'] == 'clause-upheld' for entry in review['basis']))
        self.assertTrue(all('quote' in entry for entry in review['basis']))

    def test_scoped_disclaimer_without_roof_record_needs_no_correction(self):
        issued = self.perform(request_id='ticket-disclaimer')
        self.amend_clause(upsert=[disclaimer_row()])
        review = self.review('ticket-disclaimer')
        self.assertEqual(review['reviewed_release'], 2)
        self.assertEqual(review['decision'], 'no-correction')
        self.assertEqual(review['summary'], 'cited-basis-upheld')
        self.assertIn('roof-disclaimer', review['unapplied_changes'])
        self.assertNotIn('correction', review)
        self.assertEqual(self.portal.clause_registry.issued_statement('ticket-disclaimer'), issued)

    def test_amended_cited_clause_requires_correction(self):
        self.perform(request_id='ticket-amended')
        amended = dict(self.first) | {'text': '  Ceiling seepage must be acknowledged within 72 hours from the logged request.\nSupplement updated in the operations register.'}
        self.amend_clause(upsert=[amended])
        review = self.review('ticket-amended')
        self.assertEqual(review['decision'], 'correction-required')
        self.assertEqual(review['summary'], 'cited-basis-invalidated')
        entry = next(item for item in review['basis'] if item['warranty_clause'] == 'leak-sla')
        self.assertEqual(entry['disposition'], 'clause-amended')
        self.assertEqual(entry['current_row_version'], 2)
        self.assertEqual(review['correction']['todo'], 'issue-correction')
        self.assertIn('leak-sla:clause-amended', review['correction']['grounds'])

    def test_withdrawn_cited_clause_requires_correction(self):
        self.perform(request_id='ticket-withdrawn')
        self.amend_clause(remove=['leak-sla'])
        review = self.review('ticket-withdrawn')
        self.assertEqual(review['decision'], 'correction-required')
        entry = next(item for item in review['basis'] if item['warranty_clause'] == 'leak-sla')
        self.assertEqual((entry['disposition'], entry['current_row_version']), ('clause-withdrawn', None))

    def test_revoked_authority_withholds_original_text(self):
        self.perform(request_id='ticket-revoked')
        self.portal.clause_registry.publish(self.sample['incident'])
        review = self.review('ticket-revoked')
        self.assertEqual(review['decision'], 'no-correction')
        self.assertTrue(all('quote' not in entry for entry in review['basis']))
        self.assertTrue(all(entry['quote_withheld'] for entry in review['basis']))
        self.assertNotIn('Ceiling seepage must be acknowledged', json.dumps(review, ensure_ascii=False))
        insider = self.review('ticket-revoked', actor=WarrantyProvisionReader('field-tech', ('maintenance',)))
        self.assertTrue(any('quote' in entry for entry in insider['basis']))

    def test_same_release_retry_does_not_duplicate_correction(self):
        self.perform(request_id='ticket-retry')
        amended = dict(self.first) | {'text': '  Ceiling seepage must be acknowledged within 72 hours from the logged request.\nSupplement updated in the operations register.'}
        self.amend_clause(upsert=[amended])
        first = self.review('ticket-retry')
        self.assertEqual(first['decision'], 'correction-required')
        again = self.review('ticket-retry')
        self.assertEqual(first, again)
        self.assertEqual(self.review_rows('ticket-retry'), [(2,)])
        self.amend_clause(clause_edition_id=2, upsert=[dict(self.first)])
        followup = self.review('ticket-retry')
        self.assertEqual(followup['decision'], 'no-correction')
        self.assertEqual(self.review_rows('ticket-retry'), [(2,), (3,)])

    def test_referral_reply_has_no_cited_basis(self):
        self.portal.clause_registry.publish(self.sample['incident'])
        self.perform(request_id='ticket-fallback')
        review = self.review('ticket-fallback')
        self.assertEqual(review['decision'], 'no-correction')
        self.assertEqual(review['summary'], 'no-cited-basis')
        self.assertEqual(review['basis'], [])

    def test_unknown_ticket_is_rejected(self):
        with self.assertRaises(Rejected) as caught:
            self.review('ticket-missing')
        self.assertEqual(caught.exception.code, 'unknown-receipt')
        self.assertEqual(caught.exception.status, 404)

    def test_review_body_is_validated(self):
        with self.assertRaises(Rejected) as caught:
            self.review('ticket-x', extra='nope')
        self.assertEqual(caught.exception.code, 'unknown-fields')
        with self.assertRaises(Rejected) as caught:
            self.portal.review({'request_id': 'ticket-x'}, self.reader)
        self.assertEqual(caught.exception.code, 'invalid-integer')
