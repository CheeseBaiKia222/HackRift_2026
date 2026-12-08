import json
import unittest

from haltkey.engine import Venue
from haltkey.models import Status


class BraceletBreakTests(unittest.TestCase):
    def setUp(self):
        self.v = Venue(seed=1)
        self.g = self.v.check_in('Test', 75, 'male', 'locker')
        self.v.schedule_drink(self.g.id, 1, 'wine')
        self.v.advance(60)

    def test_removal_freezes_display_but_leaves_gap_in_history(self):
        before = self.v._guest_json(self.g)
        self.v.tamper(self.g.id, 'remove')
        self.v.serve_drink(self.g.id, 'cocktail')
        self.v.advance(30)
        after = self.v._guest_json(self.g)
        self.assertEqual(before['reading'], after['reading'])
        self.assertEqual(before['reading_at'], after['reading_at'])
        self.assertTrue(after['reading_paused'])
        self.assertTrue(self.g.access.locked)
        self.assertIsNone(self.g.latest.reading)
        self.assertIsNone(self.g.latest.estimate)
        self.assertNotEqual(before['true_bac'], after['true_bac'])
        self.assertNotEqual(self.g.status, Status.VOIDED)

    def test_rewear_resumes_current_input_without_filling_gap(self):
        self.v.tamper(self.g.id, 'remove')
        self.v.advance(30)
        old_estimate = self.g.bracelet._estimate
        current_input = self.g.point_at(self.v.t - 40).bac
        expected_estimate = old_estimate + (current_input - old_estimate) / 12
        self.v.wear_bracelet(self.g.id)
        self.assertAlmostEqual(self.g.bracelet.estimate, expected_estimate)
        self.assertFalse(self.v._guest_json(self.g)['reading_paused'])
        self.assertEqual(self.g.last_reading_at, self.v.t)
        self.assertTrue(all(p.reading is None for p in self.g.hist[-30:-1]))
        self.assertEqual(self.g.slope(self.v.t), 0)
        self.v.advance(1)
        self.assertIsNotNone(self.g.latest.reading)

    def test_rewear_does_not_clear_existing_lock(self):
        self.g.status = Status.LOCKED
        self.g.why = 'Existing lock'
        self.v.tamper(self.g.id, 'remove')
        self.v.advance(20)
        self.v.wear_bracelet(self.g.id)
        self.assertEqual(self.g.status, Status.LOCKED)
        self.assertEqual(self.g.why, 'Existing lock')
        self.assertTrue(self.g.access.locked)

    def test_broken_clasp_cannot_be_reworn(self):
        self.v.tamper(self.g.id, 'break')
        self.assertEqual(self.g.status, Status.VOIDED)
        with self.assertRaises(ValueError):
            self.v.wear_bracelet(self.g.id)
        self.v.return_bracelet(self.g.id)
        self.assertTrue(self.g.kiosk.damaged)

    def test_returned_bracelet_cannot_be_reworn(self):
        self.v.tamper(self.g.id, 'remove')
        self.v.return_bracelet(self.g.id)
        self.assertFalse(self.g.kiosk.damaged)
        with self.assertRaises(ValueError):
            self.v.wear_bracelet(self.g.id)

    def test_already_worn_rejected(self):
        with self.assertRaises(ValueError):
            self.v.wear_bracelet(self.g.id)

    def test_checkout_still_requires_breath_test(self):
        self.v.tamper(self.g.id, 'remove')
        self.v.advance(15)
        self.v.wear_bracelet(self.g.id)
        with self.assertRaises(ValueError):
            self.v.breath_test(self.g.id)
        self.assertTrue(self.g.access.locked)
        self.v.return_bracelet(self.g.id)
        self.assertNotEqual(self.g.status, Status.RELEASED)
        self.assertTrue(self.v.breath_test(self.g.id)['passed'])

    def test_repeated_breaks_keep_last_reading(self):
        for _ in range(3):
            before = self.g.bracelet.last_reading
            self.v.tamper(self.g.id, 'remove')
            self.v.advance(5)
            self.assertEqual(self.g.bracelet.last_reading, before)
            self.v.wear_bracelet(self.g.id)
        self.assertNotEqual(self.g.status, Status.VOIDED)


    def test_skin_contact_without_sweat_does_not_update(self):
        before = self.v._guest_json(self.g)
        self.v.set_sensor_signal(self.g.id, False)
        self.v.advance(30)
        after = self.v._guest_json(self.g)
        self.assertTrue(after['skin_contact'])
        self.assertFalse(after['sensor_sensed'])
        self.assertTrue(after['reading_paused'])
        self.assertEqual(after['reading'], before['reading'])
        self.assertEqual(after['reading_at'], before['reading_at'])
        self.assertIsNone(self.g.latest.reading)
        self.assertIsNone(self.g.bracelet.estimate)
        self.assertTrue(self.g.access.locked)
        self.v.set_sensor_signal(self.g.id, True)
        self.assertTrue(self.v._guest_json(self.g)['sensor_sensed'])
        self.assertEqual(self.g.last_reading_at, self.v.t)

    def test_rewear_without_sweat_keeps_reading_frozen(self):
        self.v.set_sensor_signal(self.g.id, False)
        before = self.v._guest_json(self.g)
        self.v.tamper(self.g.id, 'remove')
        self.v.advance(10)
        self.v.wear_bracelet(self.g.id)
        after = self.v._guest_json(self.g)
        self.assertTrue(after['skin_contact'])
        self.assertTrue(after['reading_paused'])
        self.assertEqual(after['reading_at'], before['reading_at'])
        self.assertEqual(after['reading'], before['reading'])

    def test_sweat_alone_does_not_resume_off_wrist_sensor(self):
        self.v.tamper(self.g.id, 'remove')
        self.v.set_sensor_signal(self.g.id, True)
        self.v.advance(5)
        self.assertFalse(self.g.bracelet.sensor_sensed)
        self.assertIsNone(self.g.latest.reading)
        self.v.return_bracelet(self.g.id)
        with self.assertRaises(ValueError):
            self.v.set_sensor_signal(self.g.id, True)


class BraceletApiTests(unittest.IsolatedAsyncioTestCase):
    async def request(self, path, body=None):
        from haltkey.api import app
        data = json.dumps(body).encode() if body is not None else b''
        messages = []
        async def receive():
            return {'type': 'http.request', 'body': data, 'more_body': False}
        async def send(message):
            messages.append(message)
        await app({'type': 'http', 'asgi': {'version': '3.0'}, 'http_version': '1.1',
                   'method': 'POST', 'scheme': 'http', 'path': path, 'raw_path': path.encode(),
                   'query_string': b'', 'headers': [(b'content-type', b'application/json')],
                   'client': ('test', 1), 'server': ('test', 80)}, receive, send)
        status = next(m['status'] for m in messages if m['type'] == 'http.response.start')
        payload = b''.join(m.get('body', b'') for m in messages if m['type'] == 'http.response.body')
        return status, json.loads(payload)

    async def test_http_remove_and_rewear(self):
        from haltkey.api import sim
        sim.reset()
        sim.speed = 0
        self.assertEqual((await self.request('/api/guests/1/bracelet/wear'))[0], 400)
        self.assertEqual((await self.request('/api/guests/1/tamper', {'kind': 'remove'}))[0], 200)
        before = sim.venue._guest_json(sim.venue.get(1))
        sim.venue.advance(15)
        self.assertEqual(sim.venue._guest_json(sim.venue.get(1))['reading'], before['reading'])
        self.assertEqual((await self.request('/api/guests/1/bracelet/wear'))[0], 200)
        self.assertFalse(sim.venue._guest_json(sim.venue.get(1))['reading_paused'])
        self.assertEqual((await self.request('/api/guests/999/bracelet/wear'))[0], 404)
        await self.request('/api/guests/1/tamper', {'kind': 'break'})
        self.assertEqual((await self.request('/api/guests/1/bracelet/wear'))[0], 400)

    async def test_http_sensor_signal(self):
        from haltkey.api import sim
        sim.reset()
        sim.speed = 0
        self.assertEqual((await self.request('/api/guests/1/bracelet/signal', {'sensed': False}))[0], 200)
        guest = sim.venue._guest_json(sim.venue.get(1))
        self.assertTrue(guest['skin_contact'])
        self.assertFalse(guest['sensor_sensed'])
        self.assertTrue(guest['reading_paused'])
        self.assertEqual((await self.request('/api/guests/1/bracelet/signal', {'sensed': True}))[0], 200)
        self.assertTrue(sim.venue._guest_json(sim.venue.get(1))['sensor_sensed'])
        self.assertEqual((await self.request('/api/guests/1/bracelet/signal', {'sensed': 'yes'}))[0], 422)
        self.assertEqual((await self.request('/api/guests/999/bracelet/signal', {'sensed': True}))[0], 404)

    async def test_http_cancel_ride(self):
        from haltkey.api import sim
        sim.reset()
        sim.speed = 0
        g = sim.venue.get(1)
        g.status = Status.LOCKED
        self.assertEqual((await self.request('/api/guests/1/ride/cancel'))[0], 400)
        self.assertEqual((await self.request('/api/guests/1/alternative', {'choice':'ride'}))[0], 200)
        self.assertEqual((await self.request('/api/guests/1/ride/cancel'))[0], 200)
        self.assertEqual(g.status, Status.LOCKED)
        self.assertIsNone(g.ride_eta)
        self.assertTrue(g.access.locked)
        self.assertEqual((await self.request('/api/guests/999/ride/cancel'))[0], 404)
