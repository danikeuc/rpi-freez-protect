"""Regression cases for the linked-image gate using synthetic bytes only."""

import unittest

from verify_action_isolation import (
    DUMMY_HUB_CA,
    FIXTURE,
    MANAGED,
    REPORT,
    TARGETS,
    verify,
    verify_symbols,
)


def sample(target: str) -> bytes:
    header = bytearray(24)
    header[0], header[12] = 0xe9, 9
    markers = list(TARGETS[target])
    if target == FIXTURE:
        markers = [m + b" HTTP/1.0\r\n" if m.startswith(b"POST ") else m for m in markers]
    return bytes(header) + b"\0".join(markers)


class ImageIsolation(unittest.TestCase):
    def test_legacy_and_observation_protocols_are_isolated(self):
        for target in TARGETS:
            if target != FIXTURE:
                for marker in (b"/api/v1/display/status", b"X-Display-Token:"):
                    with self.subTest(target=target, marker=marker), self.assertRaises(ValueError):
                        verify(target, sample(target) + marker)
            if target in (FIXTURE, "gen4_28ct_offline", "gen4_28_bench", "gen4_28_touch_probe"):
                with self.assertRaises(ValueError):
                    verify(target, sample(target) + b"/api/v1/display/observation")

    def test_only_readers_link_the_dummy_hub_anchor(self):
        for target in TARGETS:
            image = sample(target)
            with self.subTest(target=target), self.assertRaises(ValueError):
                if DUMMY_HUB_CA in image:
                    verify(target, image.replace(DUMMY_HUB_CA, b""))
                else:
                    verify(target, image + DUMMY_HUB_CA)

    def test_linked_action_sender_and_queue(self):
        symbols = "1234 T gen4::send_action(int)\n4321 b (anonymous namespace)::requests"
        verify_symbols(FIXTURE, symbols)
        for target in TARGETS:
            if target != FIXTURE:
                verify_symbols(target, "")
                for symbol in symbols.splitlines():
                    with self.assertRaises(ValueError):
                        verify_symbols(target, symbol)
            else:
                for symbol in symbols.splitlines():
                    with self.assertRaises(ValueError):
                        verify_symbols(target, symbol)

    def test_target_signatures(self):
        for target in TARGETS:
            with self.subTest(target=target):
                verify(target, sample(target))
                with self.assertRaises(ValueError):
                    verify(target, bytes(24))
                with self.assertRaises(ValueError):
                    verify(target, sample(target).replace(TARGETS[target][0], b""))

    def test_report_exception_cannot_hide_other_writes(self):
        for target in TARGETS:
            for marker in (b"POST ", b"POST /other HTTP/1.0\r\n",
                           b"/api/v1/lights/actions", b"/control\0", b"/roon/dial/v1/"):
                with self.subTest(target=target, marker=marker), self.assertRaises(ValueError):
                    verify(target, sample(target) + marker)
            if target != MANAGED:
                with self.assertRaises(ValueError):
                    verify(target, sample(target) + REPORT)

    def test_fixture_controls_fail_in_managed_or_ordinary_images(self):
        for target in (MANAGED, "gen4_28", "gen4_28ct"):
            for marker in (b"/api/v1/display/actions/drain", b"IZPUST", b"DRZI 2s ZA TUS"):
                with self.subTest(target=target, marker=marker), self.assertRaises(ValueError):
                    verify(target, sample(target) + marker)


if __name__ == "__main__":
    unittest.main()
