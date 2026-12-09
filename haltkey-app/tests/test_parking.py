import unittest
from haltkey.engine import Venue
from haltkey.models import Status
from haltkey.seed import build_demo_venue
from haltkey import config

class ParkingTests(unittest.TestCase):
    def setUp(self):
        self.v = Venue(seed=1)
    def guest(self, name='Patron'):
        return self.v.check_in(name, 75, 'male', 'locker')
    def test_demo_assigns_unique_bays(self):
        v=build_demo_venue(seed=1)
        bays=[g['parking_bay'] for g in v.snapshot()['guests']]
        self.assertEqual(bays,['A01','A02','A03','A04','A05'])
        self.assertEqual(len(set(bays)),5)
    def test_release_frees_bay_and_new_guest_reuses_it(self):
        first, second = self.guest('First'), self.guest('Second')
        bay=first.parking_bay
        second_bay=second.parking_bay
        self.v.return_bracelet(first.id)
        self.assertTrue(self.v.breath_test(first.id)['passed'])
        self.assertIsNone(first.parking_bay)
        self.assertEqual(second.parking_bay,second_bay)
        self.assertEqual(self.guest('Third').parking_bay,bay)
    def test_alcohol_lock_retains_bay_and_locks_access(self):
        g=self.guest(); bay=g.parking_bay
        for t in range(1,60,6): self.v.schedule_drink(g.id,t,'shot')
        self.v.advance(180)
        self.assertEqual(g.status,Status.LOCKED)
        self.assertTrue(g.access.locked)
        self.assertEqual(g.parking_bay,bay)
    def test_alternatives_keep_vehicle_parked(self):
        for choice in ['ride','driver','overnight']:
            with self.subTest(choice=choice):
                g=self.guest(choice); bay=g.parking_bay;g.status=Status.LOCKED
                self.v.choose_alternative(g.id,choice)
                self.assertEqual(g.parking_bay,bay)
                if choice=='driver':
                    self.v.request_driver(g.id,1,"message")
                    for action in ("accept","arrive","verify"):self.v.driver_event(g.id,action)
                    self.v.return_bracelet(g.id)
                    self.assertTrue(self.v.driver_breath_test(g.id)['passed'])
                    self.assertIsNone(g.parking_bay)
    def test_full_carpark_rejects_until_bay_freed(self):
        guests=[self.guest(str(i)) for i in range(len(config.PARKING_BAYS))]
        with self.assertRaisesRegex(ValueError,'full'):self.guest('Overflow')
        self.assertEqual(len(self.v.guests),106)
        first=guests[0];self.v.return_bracelet(first.id);self.v.breath_test(first.id)
        self.assertEqual(self.guest('New').parking_bay,'A01')
