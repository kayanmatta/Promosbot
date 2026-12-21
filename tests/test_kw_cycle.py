import unittest
from unittest.mock import Mock, patch
from datetime import datetime, timezone
from kw_cycle import plan_cycle


class CyclePlanningTests(unittest.TestCase):
    @patch('kw_cycle.scan')
    def test_disabled_and_missing_sources(self, scan):
        for env in ({}, {'KW_PLAN_ON_CYCLE':'1'}):
            self.assertIsNone(plan_cycle(None, [], None, None, environ=env))
        scan.assert_not_called()

    @patch('kw_cycle.scan', return_value=([], True))
    def test_current_products_and_failed_sources(self, scan):
        store, settings = Mock(), Mock()
        good, bad = Mock(source='amazon'), Mock(source='shopee')
        now = datetime.now(timezone.utc)
        result = plan_cycle(store, [good,bad], settings, now, failed_sources={'shopee'},
                            environ={'KW_PLAN_ON_CYCLE':'1','KW_RADAR_SOURCES':' a, b ', 'KW_ACCOUNT_AMAZON':'own'})
        scan.assert_called_once_with(store, {'a','b'}, [good], settings,
                                     {'amazon':'own','shopee':'','mercadolivre':''}, now)
        self.assertFalse(result['publication'])
