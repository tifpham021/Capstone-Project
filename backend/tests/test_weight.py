"""Scale conversion and failure behavior without GPIO hardware."""
import pytest

from backend.common import ServiceError
from backend.orders import DEMO_ORDER
from backend.weight import HX711Sensor, create_weight_sensor
from backend.cameras import CameraMonitor


def test_calibrated_weight_and_tare(monkeypatch):
    monkeypatch.setenv('RETURNSCAN_HX711_COUNTS_PER_GRAM', '-100')
    monkeypatch.setenv('RETURNSCAN_HX711_OFFSET', '1000')
    sensor = HX711Sensor()
    monkeypatch.setattr(sensor, '_average', lambda: -16100)
    assert sensor.reading()['measured_weight_g'] == 171
    assert sensor.check(DEMO_ORDER)['within_tolerance'] is True
    sensor.reading(tare=True)
    assert sensor.reading()['measured_weight_g'] == 0
    with pytest.raises(ServiceError):
        sensor.check(DEMO_ORDER)


def test_uncalibrated_exposes_raw_but_cannot_pass(monkeypatch):
    monkeypatch.setenv('RETURNSCAN_HX711_COUNTS_PER_GRAM', '0')
    sensor = HX711Sensor()
    monkeypatch.setattr(sensor, '_average', lambda: 123)
    assert sensor.reading()['raw'] == 123
    assert sensor.reading()['measured_weight_g'] is None
    with pytest.raises(ServiceError):
        sensor.check(DEMO_ORDER)


def test_no_silent_demo_fallback(monkeypatch):
    monkeypatch.delenv('RETURNSCAN_WEIGHT_SENSOR', raising=False)
    assert isinstance(create_weight_sensor(), HX711Sensor)
    sensor = HX711Sensor()
    def fail():
        raise RuntimeError('not ready')
    monkeypatch.setattr(sensor, '_average', fail)
    with pytest.raises(ServiceError, match='not ready'):
        sensor.reading()


def test_scale_failure_preserves_images_and_is_inconclusive():
    class Verifier:
        def verify(self, *args, **kwargs):
            return {'decision': 'consistent'}
    class Sensor:
        def check(self, order):
            raise ServiceError('scale disconnected', 503)
    monitor = CameraMonitor(Verifier(), weight_sensor=Sensor())
    result = monitor._verify([b'image'], 1, DEMO_ORDER)
    assert result['results'][0]['result']['decision'] == 'consistent'
    assert result['decision'] == 'inconclusive'
    assert result['weight'] is None
    assert 'scale disconnected' in result['weight_error']


@pytest.mark.parametrize('encoded, expected', [(123456, 123456), (0xffff9c, -100)])
def test_raw_signed_conversion_and_gain_pulse(monkeypatch, encoded, expected):
    import backend.weight as module
    class GPIO:
        def __init__(self):
            self.bits = iter([0] + [(encoded >> n) & 1 for n in range(23, -1, -1)])
            self.writes = []
        def gpio_read(self, handle, pin):
            return next(self.bits)
        def gpio_write(self, handle, pin, level):
            self.writes.append(level)
    sensor = HX711Sensor()
    sensor.gpio, sensor.handle = GPIO(), 1
    monkeypatch.setattr(module.time, 'monotonic_ns', lambda: 1)
    assert sensor._raw() == expected
    assert sensor.gpio.writes == [1, 0] * 25


def test_live_scale_and_tare_routes(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient
    from backend.config import Settings
    from backend.main import create_app
    monkeypatch.setenv('RETURNSCAN_CAMERAS_ENABLED', '0')
    monkeypatch.setenv('RETURNSCAN_HX711_COUNTS_PER_GRAM', '100')
    sensor = HX711Sensor()
    monkeypatch.setattr(sensor, '_average', lambda: 17100)
    monitor = CameraMonitor(object(), weight_sensor=sensor)
    app = create_app(Settings(data_dir=tmp_path, api_key='test-key'), object())
    with TestClient(app) as client:
        app.state.camera_monitor = monitor
        assert client.get('/v1/weight').status_code == 401
        headers = {'x-api-key': 'test-key'}
        assert client.get('/v1/weight', headers=headers).json()['measured_weight_g'] == 171
        monitor.busy = True
        assert client.post('/v1/weight/tare', headers=headers).status_code == 409
        monitor.busy = False
        assert client.post('/v1/weight/tare', headers=headers).json()['measured_weight_g'] == 0
