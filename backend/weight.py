"""HX711 channel A / gain 128, using the Pi 5 compatible lgpio interface."""
from __future__ import annotations

import math
import os
from pathlib import Path
import statistics
import threading
import time

from backend.common import ServiceError
from backend.orders import DemoWeightSensor, compare_weight


class HX711Sensor:
    mode = "hx711"

    def __init__(self):
        self.lock = threading.Lock()
        self.handle = None
        self.gpio = None
        self.dt = int(os.getenv("RETURNSCAN_HX711_DT", "5"))
        self.sck = int(os.getenv("RETURNSCAN_HX711_SCK", "6"))
        self.offset = float(os.getenv("RETURNSCAN_HX711_OFFSET", "0"))
        self.scale = float(os.getenv("RETURNSCAN_HX711_COUNTS_PER_GRAM", "0"))
        if not math.isfinite(self.offset) or not math.isfinite(self.scale):
            raise ValueError("HX711 offset and counts per gram must be finite")

    def _open(self):
        if self.handle is not None:
            return
        import lgpio
        chip = os.getenv("RETURNSCAN_HX711_CHIP")
        if chip is None:
            # RP1 changed chip numbers between Raspberry Pi OS kernel versions.
            chips = [p for p in Path('/sys/bus/gpio/devices').glob('gpiochip*')
                     if (p / 'label').exists() and 'pinctrl-rp1' in (p / 'label').read_text()]
            if len(chips) != 1:
                raise RuntimeError("Set RETURNSCAN_HX711_CHIP to the RP1 gpiochip number from gpiodetect")
            chip = chips[0].name.removeprefix('gpiochip')
        handle = lgpio.gpiochip_open(int(chip))
        try:
            lgpio.gpio_claim_input(handle, self.dt)
            lgpio.gpio_claim_output(handle, self.sck, 0)
        except Exception:
            lgpio.gpiochip_close(handle)
            raise
        self.gpio, self.handle = lgpio, handle

    def _raw(self):
        self._open()
        gpio, handle = self.gpio, self.handle
        deadline = time.monotonic() + 1.5
        while gpio.gpio_read(handle, self.dt):
            if time.monotonic() >= deadline:
                raise RuntimeError("HX711 not ready: check power and DT GPIO 5 / SCK GPIO 6 wiring")
            time.sleep(0.001)
        value = 0
        for index in range(25):
            started = time.monotonic_ns()
            gpio.gpio_write(handle, self.sck, 1)
            try:
                bit = gpio.gpio_read(handle, self.dt) if index < 24 else 0
            finally:
                gpio.gpio_write(handle, self.sck, 0)
            if time.monotonic_ns() - started >= 60_000:
                # A long high pulse powers down the ADC; discard the conversion.
                raise RuntimeError("HX711 clock timing interrupted; retry with less CPU load")
            if index < 24:
                value = (value << 1) | bit
        if value in (0x7fffff, 0x800000):
            raise RuntimeError("HX711 saturated: check load cell wiring and capacity")
        return value - (1 << 24) if value & 0x800000 else value

    def _average(self):
        return statistics.median(self._raw() for _ in range(5))

    def reading(self, tare=False):
        with self.lock:
            try:
                raw = self._average()
                if tare:
                    self.offset = raw
                calibrated = self.scale != 0
                return {"sensor_mode": self.mode, "raw": raw, "offset": self.offset,
                        "calibrated": calibrated,
                        "measured_weight_g": round((raw - self.offset) / self.scale, 2) if calibrated else None,
                        "error": None if calibrated else "Calibration required: set HX711 counts per gram"}
            except Exception as exc:
                raise ServiceError(f"HX711: {exc}", 503) from exc

    def check(self, order):
        reading = self.reading()
        if not reading["calibrated"]:
            raise ServiceError(reading["error"], 503)
        return {**compare_weight(order, reading["measured_weight_g"]), "sensor_mode": self.mode}

    def close(self):
        with self.lock:
            if self.handle is not None:
                self.gpio.gpiochip_close(self.handle)
                self.handle = None


def create_weight_sensor():
    mode = os.getenv("RETURNSCAN_WEIGHT_SENSOR", "hx711")
    if mode == "demo":
        return DemoWeightSensor()
    if mode != "hx711":
        raise ValueError("RETURNSCAN_WEIGHT_SENSOR must be hx711 or demo")
    return HX711Sensor()
