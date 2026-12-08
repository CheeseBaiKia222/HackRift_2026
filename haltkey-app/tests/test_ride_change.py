import unittest
from haltkey.engine import Venue
from haltkey.models import Status

class RideChangeTests(unittest.TestCase):
    def setUp(self):
        self.v=Venue(seed=1)
        self.g=self.v.check_in('Patron',75,'male','locker')
        self.g.status=Status.LOCKED
        self.g.why='Alcohol over limit'
    def test_cancel_restores_lock_and_other_options(self):
        bay=self.g.parking_bay
        self.v.choose_alternative(self.g.id,'ride')
        self.v.cancel_ride(self.g.id)
        self.assertEqual(self.g.status,Status.LOCKED)
        self.assertEqual(self.g.why,'Alcohol over limit')
        self.assertIsNone(self.g.ride_eta)
        self.assertEqual(self.g.parking_bay,bay)
        self.assertTrue(self.g.access.locked)
        self.v.choose_alternative(self.g.id,'overnight')
        self.assertEqual(self.g.status,Status.OVERNIGHT)
    def test_tamper_review_survives_cancel(self):
        self.g.status=Status.VOIDED;self.g.bracelet.break_clasp()
        self.v.choose_alternative(self.g.id,'ride');self.v.cancel_ride(self.g.id)
        self.assertEqual(self.g.status,Status.VOIDED)
    def test_rebooking_and_repeated_cancel(self):
        for _ in range(3):
            self.v.choose_alternative(self.g.id,'ride');self.v.cancel_ride(self.g.id)
        with self.assertRaises(ValueError):self.v.cancel_ride(self.g.id)
    def test_released_session_cannot_cancel(self):
        self.g.status=Status.RELEASED
        with self.assertRaises(ValueError):self.v.cancel_ride(self.g.id)

    def test_direct_switch_from_ride_keeps_car_locked_and_parked(self):
        for choice in ['driver','overnight']:
            with self.subTest(choice=choice):
                v=Venue(seed=1);g=v.check_in('Patron',75,'male','locker')
                g.status=Status.LOCKED;bay=g.parking_bay
                v.choose_alternative(g.id,'ride')
                v.choose_alternative(g.id,choice)
                self.assertEqual(g.status.value,choice)
                self.assertIsNone(g.ride_eta)
                self.assertTrue(g.access.locked)
                self.assertEqual(g.parking_bay,bay)
    def test_switch_between_other_saved_plans(self):
        self.v.choose_alternative(self.g.id,'driver')
        self.v.choose_alternative(self.g.id,'overnight')
        self.v.choose_alternative(self.g.id,'ride')
        self.assertEqual(self.g.status,Status.RIDE)
        self.assertIsNotNone(self.g.ride_eta)
        self.v.cancel_ride(self.g.id)
        self.assertEqual(self.g.status,Status.LOCKED)
    def test_invalid_or_duplicate_choice_does_not_cancel_booking(self):
        self.v.choose_alternative(self.g.id,'ride');eta=self.g.ride_eta
        for choice in ['invalid','ride']:
            with self.assertRaises(ValueError):self.v.choose_alternative(self.g.id,choice)
            self.assertEqual(self.g.status,Status.RIDE)
            self.assertEqual(self.g.ride_eta,eta)
