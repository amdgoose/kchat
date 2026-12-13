from datetime import datetime, timezone
import unittest
from unittest.mock import patch
import current_time as clock


class ClockTests(unittest.TestCase):
    def test_paris_day_boundary_and_summer_time(self):
        s = clock.snapshot(now=datetime(2026, 9, 27, 22, 30, tzinfo=timezone.utc))
        self.assertEqual(
            (s['date'], s['time'], s['weekday'], s['utc_offset']), ('2026-09-28', '00:30:00', 'lundi', '+0200')
        )

    def test_winter_time_and_other_zone(self):
        now = datetime(2026, 12, 1, 12, tzinfo=timezone.utc)
        self.assertEqual(clock.snapshot(now=now)['time'], '13:00:00')
        self.assertEqual(clock.snapshot('UTC', now)['time'], '12:00:00')

    def test_invalid_timezone(self):
        with self.assertRaises(ValueError):
            clock.snapshot('../../etc/passwd')

    def test_context_recomputed_each_turn(self):
        with patch.object(
            clock,
            'snapshot',
            side_effect=[
                {
                    'weekday': 'dimanche',
                    'date': '2026-09-27',
                    'time': '23:59:59',
                    'timezone': 'Europe/Paris',
                    'utc_offset': '+0200',
                },
                {
                    'weekday': 'lundi',
                    'date': '2026-09-28',
                    'time': '00:00:01',
                    'timezone': 'Europe/Paris',
                    'utc_offset': '+0200',
                },
            ],
        ):
            self.assertIn('2026-09-27', clock.context())
            self.assertIn('2026-09-28', clock.context())


if __name__ == '__main__':
    unittest.main()
