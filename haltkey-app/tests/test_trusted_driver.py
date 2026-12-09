import pytest
from fastapi.testclient import TestClient
from haltkey.engine import Venue
from haltkey.models import Status
from haltkey.api import app, sim


def pending_driver():
    v=Venue(seed=1, use_model=False)
    g=v.check_in('Patron',75,'male','locker')
    g.status=Status.LOCKED
    v.choose_alternative(g.id,'driver')
    return v,g


def arrive(v,g):
    v.request_driver(g.id,1,'message')
    v.driver_event(g.id,'accept')
    v.driver_event(g.id,'arrive')


def ready(v,g):
    arrive(v,g)
    v.driver_event(g.id,'verify')
    v.return_bracelet(g.id)


def test_handover_cannot_skip_any_step():
    v,g=pending_driver();bay=g.parking_bay
    with pytest.raises(ValueError):v.driver_breath_test(g.id)
    v.request_driver(g.id,1,'call')
    with pytest.raises(ValueError):v.driver_event(g.id,'arrive')
    with pytest.raises(ValueError):v.driver_event(g.id,'verify')
    with pytest.raises(ValueError):v.driver_breath_test(g.id)
    v.driver_event(g.id,'accept')
    with pytest.raises(ValueError):v.driver_breath_test(g.id)
    v.driver_event(g.id,'arrive')
    with pytest.raises(ValueError):v.driver_breath_test(g.id)
    v.driver_event(g.id,'verify')
    with pytest.raises(ValueError):v.driver_breath_test(g.id)
    assert g.access.locked and g.parking_bay==bay
    v.return_bracelet(g.id)
    assert v.driver_breath_test(g.id)['passed']
    assert g.status==Status.RELEASED and g.released_to_driver
    assert not g.access.locked and g.parking_bay is None
    assert g.driver_request.state=='completed'


@pytest.mark.parametrize('channel',['call','message'])
@pytest.mark.parametrize('source',['here','contact'])
def test_manual_contact_and_simulated_request(channel,source):
    v,g=pending_driver()
    contact=v.add_driver_contact(g.id,' New Friend ',' 0000 0204 ',source)
    v.request_driver(g.id,contact.id,channel)
    snapshot=v._guest_json(g)
    assert snapshot['driver_contacts'][-1]['name']=='New Friend'
    assert snapshot['driver_request']['channel']==channel
    assert snapshot['driver_request']['state']=='waiting'
    assert g.access.locked
    assert 'No real communication' in v.events[-1].msg


@pytest.mark.parametrize('outcome',['decline','no_response'])
def test_unsuccessful_response_can_choose_another_contact(outcome):
    v,g=pending_driver();v.request_driver(g.id,1,'call')
    v.driver_event(g.id,outcome)
    with pytest.raises(ValueError):v.driver_event(g.id,'arrive')
    v.request_driver(g.id,2,'message')
    assert g.driver_request.contact_id==2 and g.driver_request.state=='waiting'
    assert g.access.locked


def test_cancel_clears_verification_and_blocks_stale_handover():
    v,g=pending_driver();ready(v,g)
    v.driver_event(g.id,'cancel')
    assert not g.driver_request.identity_verified
    with pytest.raises(ValueError):v.driver_breath_test(g.id)
    v.request_driver(g.id,2,'call')
    assert not g.driver_request.identity_verified
    with pytest.raises(ValueError):v.driver_breath_test(g.id)


def test_failed_driver_test_keeps_car_and_allows_retest():
    v,g=pending_driver();ready(v,g);bay=g.parking_bay
    assert not v.driver_breath_test(g.id,.12)['passed']
    assert g.status==Status.DRIVER and g.access.locked and g.parking_bay==bay
    assert any(a.kind=='driver' for a in v.alerts.values())
    assert g.driver_request.breath_pct>=v.limit
    assert v.driver_breath_test(g.id,0)['passed']


def test_switching_travel_option_invalidates_old_request():
    v,g=pending_driver();arrive(v,g)
    v.choose_alternative(g.id,'overnight')
    assert g.driver_request is None and g.access.locked
    with pytest.raises(ValueError):v.driver_event(g.id,'verify')
    v.choose_alternative(g.id,'driver')
    with pytest.raises(ValueError):v.driver_breath_test(g.id)


def test_invalid_contact_or_channel_does_not_replace_request():
    v,g=pending_driver()
    for contact_id,channel in [(999,'call'),(1,'sms-real')]:
        with pytest.raises(ValueError):v.request_driver(g.id,contact_id,channel)
        assert g.driver_request is None
    v.request_driver(g.id,1,'message')
    with pytest.raises(ValueError):v.request_driver(g.id,2,'call')
    assert g.driver_request.contact_id==1


@pytest.mark.parametrize('name,phone,source',[(' ','000001','contact'),('A','abcde','contact'),('A','-----','here'),('A','000001','other')])
def test_contact_validation(name,phone,source):
    v,g=pending_driver();count=len(g.driver_contacts)
    with pytest.raises(ValueError):v.add_driver_contact(g.id,name,phone,source)
    assert len(g.driver_contacts)==count


def test_contacts_are_isolated_between_patrons():
    v,g=pending_driver();other=v.check_in('Other',75,'male','locker')
    contact=v.add_driver_contact(g.id,'My Friend','00000123')
    other.status=Status.LOCKED;v.choose_alternative(other.id,'driver')
    with pytest.raises(ValueError):v.request_driver(other.id,contact.id,'call')


def test_http_contact_to_verified_driver_handover():
    sim.reset();sim.speed=0
    g=sim.venue.get(1);g.status=Status.LOCKED
    G='/api/guests/1'
    with TestClient(app) as c:
        assert c.post(G+'/alternative',json={'choice':'driver'}).status_code==200
        contact=c.post(G+'/driver/contacts',json={'name':'Demo Friend','phone':'0000 0234','source':'here'})
        assert contact.status_code==201
        assert c.post(G+'/driver/request',json={'contact_id':contact.json()['id'],'channel':'message'}).status_code==200
        assert c.post(G+'/kiosk/driver-test').status_code==400
        for action in ['accept','arrive','verify']:
            assert c.post(G+'/driver/event',json={'action':action}).status_code==200
        assert c.post(G+'/kiosk/driver-test').status_code==400
        assert c.post(G+'/kiosk/return').status_code==200
        assert not c.post(G+'/kiosk/driver-test',json={'driver_bac':.12}).json()['passed']
        assert c.post(G+'/kiosk/driver-test',json={'driver_bac':0}).json()['passed']
        assert g.released_to_driver and g.parking_bay is None


def test_http_validation_and_unknown_guest():
    sim.reset();sim.speed=0
    with TestClient(app) as c:
        assert c.post('/api/guests/999/driver/request',json={'contact_id':1,'channel':'call'}).status_code==404
        assert c.post('/api/guests/1/driver/event',json={'action':'unlock'}).status_code==422
        assert c.post('/api/guests/1/kiosk/driver-test',json={'driver_bac':-1}).status_code==422
