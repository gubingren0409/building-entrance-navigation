"""Guard publication dates, service-row scope, and the forecast arrival check."""
from datetime import date, datetime, timedelta
from unittest import TestCase
from unittest.mock import patch

from harvard_library_hours import PublishedHours, calendar_today, dated_calendar, posted_calendar
from harvard_live import LiveNavigation
from harvard_notices import NY


def week(number, first, cells, *, today=None, wrong_day=None):
    dates = [first + timedelta(days=i) for i in range(7)]
    head = ['<th></th>']
    for day in dates:
        marker = ' class="s-lc-h-today-h"' if day == today else ''
        value = day.strftime('%b %d %A') if day != wrong_day else 'Jan 19 Friday'
        head.append(f'<th{marker}>{value}</th>')
    days = ['<td class="s-lc-h-today">' + value + '</td>' if day == today else '<td>' + value + '</td>'
            for day, value in zip(dates, cells, strict=True)]
    markup = '<tr class="s-lc-h-loc s-lc-h-tr_8228"><td>Houghton Library</td>' + ''.join(days) + '</tr>'
    subservice = '<tr class="s-lc-h-subloc s-lc-h-tr_8228"><td>Houghton Library</td>' + '<td>24 Hours</td>' * 7 + '</tr>'
    return (f'<div id="s-lc-w-w{number}-106669" class="s-lc-h-sw">'
            '<table class="s-lc-h-w"><tr>' + ''.join(head) + '</tr>' + markup + subservice + '</table></div>')


class LibraryPublication(TestCase):
    def test_primary_building_scope_and_year_crossover(self):
        now = datetime(2026, 12, 27, 18, tzinfo=NY)
        first = week(1, now.date(), ['Closed'] * 7, today=now.date())
        second = week(2, date(2027, 1, 3), ['Closed', '10am – 5pm', '10am – 5pm', 'Closed', 'Closed', 'Closed', 'Closed'])
        day, current = calendar_today(first + second, now)
        days = dated_calendar(first + second, day)
        hours = PublishedHours.from_row({'checked_at': now, 'calendar': (day, current), 'calendar_days': days})
        self.assertEqual(hours.next_open('houghton', now), datetime(2027, 1, 4, 10, tzinfo=NY))
        self.assertEqual(hours.at('houghton', datetime(2027, 1, 4, 11, tzinfo=NY)),
                         ('SCHEDULED_OPEN', datetime(2027, 1, 4, 17, tzinfo=NY)))

    def test_zero_padded_local_today_is_recognized(self):
        now = datetime(2027, 1, 3, 12, tzinfo=NY)
        html = week(1, now.date(), ['Closed'] * 7, today=now.date())
        self.assertEqual(calendar_today(html, now), (now.date(), {'houghton': []}))

    def test_invalid_intervening_week_does_not_license_later_opening(self):
        anchor = date(2026, 12, 27)
        first = week(1, anchor, ['Closed'] * 7, today=anchor)
        second = week(2, date(2027, 1, 3), ['10am – 5pm'] * 7, wrong_day=date(2027, 1, 3))
        third = week(3, date(2027, 1, 10), ['10am – 5pm'] * 7)
        hours = PublishedHours(datetime(2026, 12, 27, 8, tzinfo=NY), dated_calendar(first + second + third, anchor))
        self.assertIsNone(hours.next_open('houghton', hours.observed_at))
        self.assertEqual(hours.at('houghton', datetime(2027, 1, 10, 11, tzinfo=NY)), ('UNKNOWN', None))

    def test_explicit_current_sublocation_is_never_the_building(self):
        now = datetime(2026, 12, 27, 18, tzinfo=NY)
        html = week(1, now.date(), ['10am – 11pm'] * 7, today=now.date()).replace('s-lc-h-loc ', 's-lc-h-subloc ')
        self.assertNotIn('houghton', calendar_today(html, now)[1])
        self.assertNotIn('houghton', posted_calendar(html, now)[0][1])

    def test_woodberry_hours_are_separate_and_unpublished_days_remain_unknown(self):
        now = datetime(2027, 1, 24, 15, tzinfo=NY)
        html = week(1, now.date(), ['–', '10am – 10pm', 'Closed', '–', '–', '–', '–'], today=now.date())
        service = html.replace('8228', '8235').replace('Houghton Library', 'Woodberry Poetry Room')
        dates = dated_calendar(service, now.date())
        hours = PublishedHours(now, dates)
        self.assertEqual(hours.at('woodberry', now), ('UNKNOWN', None))
        self.assertEqual(hours.at('woodberry', now + timedelta(days=1)),
                         ('SCHEDULED_OPEN', now.replace(day=25, hour=22)))
        self.assertEqual(hours.at('woodberry', now + timedelta(days=2)), ('SCHEDULED_CLOSED', None))
        self.assertNotIn('woodberry', calendar_today(service.replace('s-lc-h-loc ', ''), now)[1])
        wrong_resource = dated_calendar(service.replace('8235', '7266'), now.date())
        self.assertNotIn('woodberry', wrong_resource.get(now.date() + timedelta(days=1), {}))

    def test_continuous_across_multiple_explicit_days(self):
        day = date(2027, 1, 24)
        html = week(1, day, ['Closed', '9am – 12am', '24 Hours', '24 Hours', '24 Hours', '12am – 10pm', 'Closed'], today=day)
        hours = PublishedHours(datetime(2027, 1, 24, 8, tzinfo=NY), dated_calendar(html, day))
        self.assertEqual(hours.at('houghton', datetime(2027, 1, 25, 12, tzinfo=NY)),
                         ('SCHEDULED_OPEN', datetime(2027, 1, 29, 22, tzinfo=NY)))

    def test_eta_after_data_refresh_period_still_respects_known_closing(self):
        now = datetime(2026, 12, 25, 16, 50, tzinfo=NY)
        closing = now + timedelta(minutes=10)
        app = LiveNavigation()
        app.accept_refresh(({'id': 'D01', 'status': 'FETCHED', 'checked_at': now, 'claims': [],
                             'calendar': (now.date(), {'houghton': [(now - timedelta(hours=1), closing)]})},))
        plan = {'status': 'ROUTE', 'building': 'houghton', 'distance_m': 1039.326,
                'route': [(325229.0, 4693036.0), (325810.0, 4693350.0)], 'door': {'node': 1736}}
        with patch.object(app.nav, 'plan', return_value=plan):
            result = app.plan({'x': 325229.0, 'y': 4693036.0, 'building': 'houghton', 'identity': 'visitor'}, now=now)
        self.assertEqual(result['status'], 'ARRIVAL_AFTER_CLOSE')
        self.assertEqual(result['calendar_closed_at'], closing.isoformat())
        self.assertGreater(datetime.fromisoformat(result['arrival_estimate_local']), closing)
