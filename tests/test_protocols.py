import unittest
from unittest import mock

from tests import SRC  # noqa: F401

from kreo_backlight.core.layout import KEYS
from kreo_backlight.device import usb, wireless


class FakeUsb:
    def __init__(self, result=usb.REPORT_SIZE, reply=None):
        self.result = result
        self.reply = reply
        self.sent = []

    def send_feature_report(self, data):
        self.sent.append(bytes(data))
        return self.result

    def get_feature_report(self, report_id, size):
        return list(self.reply)

    def error(self):
        return "fake failure"

    def close(self):
        pass


class UsbTests(unittest.TestCase):
    def test_live_header_is_exact(self):
        report = usb.live_report(bytes(378))
        self.assertEqual(report[:8], bytes.fromhex("06 08 00 00 01 00 7a 01"))
        self.assertEqual(len(report), 520)

    def test_frame_size_is_checked(self):
        with self.assertRaises(ValueError):
            usb.live_report(bytes(10))

    def test_failed_send_raises(self):
        transport = usb.UsbTransport(FakeUsb(result=-1), {"path": b"x"})
        with self.assertRaises(usb.TransportError):
            transport.send_frame(bytes(378))

    def test_rate_floor_is_start_to_start(self):
        device = FakeUsb()
        transport = usb.UsbTransport(device, {"path": b"x"})
        clock = [100.0]
        sleeps = []
        with mock.patch.object(usb.time, "perf_counter", lambda: clock[0]), \
                mock.patch.object(usb.time, "sleep", lambda s: sleeps.append(s) or clock.__setitem__(0, clock[0] + s)):
            transport.send_frame(bytes(378))
            clock[0] += 1 / 30  # the next frame is due 33 ms later
            transport.send_frame(bytes(378))
            self.assertEqual(sleeps, [])  # 30 fps never waits
            transport.send_frame(bytes(378))  # sent immediately after: must wait for the floor
            self.assertEqual(len(sleeps), 1)
            self.assertAlmostEqual(sleeps[0], usb.MIN_FRAME_GAP, places=6)

    def test_read_block_validates_marker(self):
        block = bytes(510) + b"\x5a\xa5"
        reply = bytes((6, 0x83, 0, 0, 1, 0, 0, 2)) + block
        transport = usb.UsbTransport(FakeUsb(reply=reply), {"path": b"x"})
        with mock.patch.object(usb.time, "sleep", lambda s: None):
            self.assertEqual(transport.read_keymap(), block)
        bad = bytes((6, 0x83, 0, 0, 1, 0, 0, 2)) + bytes(512)
        transport = usb.UsbTransport(FakeUsb(reply=bad), {"path": b"x"})
        with mock.patch.object(usb.time, "sleep", lambda s: None):
            self.assertIsNone(transport.read_keymap())


class WirelessTests(unittest.TestCase):
    def test_packet_layout_and_checksum(self):
        packet = wireless.build_packet(0x88, 2, 1, 1, b"\x01\x02\x03")
        self.assertEqual(packet[:5], bytes((0x13, 0x88, 2, 1, 0x13)))
        self.assertEqual(packet[19], sum(packet[:19]) & 0xFF)
        self.assertTrue(wireless.is_valid_packet(packet))

    def test_read_request_matches_the_original_app(self):
        request = wireless.build_packet(wireless.CMD_READ, wireless.SUB_CONFIRM, 0, 0, b"")
        self.assertEqual(request.hex(" "), "13 44 01 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 58")

    def test_split_packets(self):
        packets = wireless.split_packets(0x88, 1, bytes(range(30)))
        self.assertEqual(len(packets), 3)
        self.assertEqual([p[3] for p in packets], [0, 1, 2])
        self.assertEqual(packets[2][4] & 0x0F, 2)

    def test_dark_frame(self):
        self.assertEqual(wireless.live_payload([]), bytes((0, 0, 0, 1, 0)))

    def test_busy_frame_fits_the_budget(self):
        frame = bytearray(378)
        for i, key in enumerate(KEYS):  # every key a different colour
            frame[key.led * 3: key.led * 3 + 3] = bytes(((i * 37) % 256, (i * 91) % 256, (i * 53) % 256 | 16))
        packets, groups = wireless.frame_packets(frame, [k.led for k in KEYS])
        payload_bytes = sum(p[4] & 0x0F for p in packets)
        self.assertLessEqual(payload_bytes, wireless.LIVE_BUDGET)
        lit = sorted(led for _, leds in groups for led in leds)
        self.assertEqual(lit, sorted(k.led for k in KEYS))  # nobody dropped, only colours merged

    def test_simple_frame_keeps_exact_colours(self):
        frame = bytearray(378)
        frame[0:3] = bytes((255, 0, 0))
        frame[3:6] = bytes((255, 0, 0))
        frame[30:33] = bytes((0, 0, 255))
        _, groups = wireless.frame_packets(frame, range(126))
        self.assertEqual(sorted(groups), [((0, 0, 255), [10]), ((255, 0, 0), [0, 1])])


if __name__ == "__main__":
    unittest.main()


class BluetoothTests(unittest.TestCase):
    def test_bluetooth_only_is_explained(self):
        from kreo_backlight.device.connector import Connector

        class FakeHid:
            def enumerate(self, vid=0, pid=0):
                if (vid, pid) == (0x3554, 0xFA08):
                    return [{"vendor_id": vid, "product_id": pid, "usage_page": 1, "usage": 6, "path": b"bt"}]
                return []

        statuses = []
        connector = Connector.__new__(Connector)
        connector.hid = FakeHid()
        connector._conflicts = ()
        connector.preference = lambda: "auto"
        connector._set = statuses.append
        connector._connect()
        self.assertEqual(statuses[-1].state, "bluetooth")
        self.assertIn("USB cable", statuses[-1].detail)
