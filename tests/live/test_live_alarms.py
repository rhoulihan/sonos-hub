"""Read-only: the household's alarms are listed. None is created, changed or deleted."""

import xml.etree.ElementTree as ET

import pytest
from soco import SoCo

from sonos_hub.gateway import check_alarm
from sonos_hub.model import Alarm
from sonos_hub.soco_gateway import SocoGateway

pytestmark = pytest.mark.live


@pytest.fixture
def gateway(live_gateway) -> SocoGateway:
    """A gateway loaded like the hub at startup, with its first snapshot taken; closed after."""
    gateway = live_gateway()
    gateway.snapshot()
    return gateway


def test_every_alarm_is_listed_and_read(gateway):
    listing = gateway.alarms()
    assert listing.unreadable == 0  # the hub reads every alarm these speakers have
    alarms = listing.alarms
    assert all(isinstance(a, Alarm) for a in alarms)
    for alarm in alarms:
        check_alarm(alarm)  # in the shape the hub saves, so each can be sent back as it is
    # None left out: as many as the speakers' own list has.
    state = gateway.snapshot()
    ip = next(room.ip for room in state.rooms.values() if room.online)
    listed = SoCo(ip).alarmClock.ListAlarms([])["CurrentAlarmList"]
    assert len(alarms) == len(ET.fromstring(listed).findall("Alarm"))
    assert list(alarms) == sorted(alarms, key=lambda a: (a.start, a.id))
