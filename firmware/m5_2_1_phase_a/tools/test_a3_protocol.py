import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MAIN = ROOT / "main"
B64 = "AAAA"
DIGEST = "a" * 64
TENANT = "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa"
PEER = "22222222-2222-4222-8222-222222222222"
OTHER = "bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb"

HARNESS = r"""
#include "lab_a3_protocol.h"
#include <stdio.h>
#include <string.h>

int main(int argc, char **argv)
{
    struct lab_a3_state state;
    lab_a3_state_init(&state);
    for (int i = 1; i < argc; i++) {
        struct lab_a3_event event;
        const int result = lab_a3_accept(&state, argv[i], strlen(argv[i]), &event);
        printf("%d %d %u %d\n", result, (int)event.type, state.chain_count,
               state.failed ? 1 : 0);
    }
    return 0;
}
"""


@unittest.skipUnless(shutil.which("gcc"), "gcc is required for the protocol test")
class A3ProtocolTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory()
        directory = Path(cls.temp.name)
        harness = directory / "harness.c"
        harness.write_text(HARNESS, encoding="utf-8")
        cls.binary = directory / "protocol-test"
        subprocess.run(
            [
                "gcc",
                "-std=c11",
                "-Wall",
                "-Wextra",
                "-Werror",
                "-I",
                str(MAIN),
                str(MAIN / "lab_a3_protocol.c"),
                str(harness),
                "-o",
                str(cls.binary),
            ],
            check=True,
            capture_output=True,
            text=True,
        )

    @classmethod
    def tearDownClass(cls):
        cls.temp.cleanup()

    def run_frames(self, *frames):
        completed = subprocess.run(
            [str(self.binary), *frames],
            check=True,
            capture_output=True,
            text=True,
        )
        return [tuple(int(value) for value in line.split()) for line in completed.stdout.splitlines()]

    def assert_result(self, frame, expected, *, previous=()):
        results = self.run_frames(*previous, frame)
        self.assertEqual(results[-1][0], expected)

    def test_accepts_one_ordered_session_and_commits_once(self):
        results = self.run_frames(
            f"CERT|LEAF|{B64}",
            f"CERT|CHAIN|{B64}",
            f"CERT|ROOT|{B64}",
            f"CERT|BROKER|{B64}",
            "BROKER|127.0.0.1|8883|localhost",
            f"TOPICS|{TENANT}|{PEER}|{OTHER}",
            f"COMMIT|{DIGEST}",
        )
        self.assertEqual([item[0] for item in results], [0] * 7)
        self.assertEqual([item[1] for item in results], [1, 2, 3, 4, 5, 6, 7])
        self.assertEqual(results[-1][2], 1)

    def test_end_is_allowed_before_or_after_partial_bootstrap(self):
        results = self.run_frames(
            f"CERT|LEAF|{B64}",
            f"END|{DIGEST}",
        )
        self.assertEqual([item[0] for item in results], [0, 0])
        self.assertEqual(results[-1][1], 8)

    def test_duplicate_and_out_of_order_certificates_are_rejected(self):
        self.assert_result(f"CERT|LEAF|{B64}", -3, previous=(f"CERT|LEAF|{B64}",))
        self.assert_result(f"CERT|CHAIN|{B64}", -2)
        self.assert_result(f"CERT|ROOT|{B64}", -2)
        self.assert_result(f"CERT|BROKER|{B64}", -2)
        self.assert_result(
            f"CERT|ROOT|{B64}",
            -3,
            previous=(f"CERT|LEAF|{B64}", f"CERT|ROOT|{B64}", f"CERT|BROKER|{B64}"),
        )

    def test_chain_count_and_duplicate_broker_are_bounded(self):
        self.assert_result(
            f"CERT|CHAIN|{B64}",
            -4,
            previous=(
                f"CERT|LEAF|{B64}",
                f"CERT|CHAIN|{B64}",
                f"CERT|CHAIN|{B64}",
            ),
        )
        self.assert_result(
            f"CERT|BROKER|{B64}",
            -3,
            previous=(
                f"CERT|LEAF|{B64}",
                f"CERT|ROOT|{B64}",
                f"CERT|BROKER|{B64}",
            ),
        )

    def test_endpoint_and_topic_frames_are_strictly_ordered(self):
        leaf_root_broker = (
            f"CERT|LEAF|{B64}",
            f"CERT|ROOT|{B64}",
        )
        self.assert_result("BROKER|127.0.0.1|8883|localhost", -2, previous=leaf_root_broker)
        self.assert_result(
            "BROKER|127.0.0.1|8883|localhost",
            -2,
            previous=(f"CERT|BROKER|{B64}",),
        )
        self.assert_result(
            f"TOPICS|{TENANT}|{PEER}|{OTHER}",
            -2,
            previous=(f"CERT|LEAF|{B64}",),
        )
        self.assert_result(
            f"TOPICS|{TENANT}|{PEER}|{OTHER}",
            -3,
            previous=(
                f"CERT|LEAF|{B64}",
                f"CERT|ROOT|{B64}",
                f"CERT|BROKER|{B64}",
                "BROKER|127.0.0.1|8883|localhost",
                f"TOPICS|{TENANT}|{PEER}|{OTHER}",
            ),
        )

    def test_commit_requires_every_public_bootstrap_fact(self):
        prior = (
            f"CERT|LEAF|{B64}",
            f"CERT|ROOT|{B64}",
            f"CERT|BROKER|{B64}",
            "BROKER|127.0.0.1|8883|localhost",
        )
        self.assert_result(f"COMMIT|{DIGEST}", -2, previous=prior)
        prior = (*prior, f"TOPICS|{TENANT}|{PEER}|{OTHER}")
        self.assert_result(f"COMMIT|{DIGEST}", 0, previous=prior)

    def test_oversized_invalid_and_noncanonical_values_are_rejected(self):
        self.assert_result("CERT|LEAF|" + "A" * 1537, -1)
        self.assert_result("CERT|LEAF|AA=A", -1)
        self.assert_result("CERT|LEAF|AAA", -1)
        self.assert_result("BROKER|127.0.0.1|0|localhost", -1)
        self.assert_result("BROKER|127.0.0.1|65536|localhost", -1)
        self.assert_result("BROKER|127.0.0.1|8883|bad/name", -1)
        self.assert_result("BROKER|" + "a" * 64 + "|8883|localhost", -1)
        self.assert_result(f"TOPICS|{TENANT.upper()}|{PEER}|{OTHER}", -1)
        self.assert_result(f"COMMIT|{DIGEST.upper()}", -1)
        self.assert_result(f"END|{'a' * 63}", -1)
        self.assert_result("CERT|LEAF|AAAA\x01", -1)
        self.assert_result("UNKNOWN", -1)
        self.assert_result(f"COMMIT|{'a' * 64}|extra", -1)

    def test_failed_state_is_sticky_and_commit_is_terminal(self):
        results = self.run_frames("UNKNOWN", f"END|{DIGEST}")
        self.assertEqual(results[0][0], -1)
        self.assertEqual(results[1][0], -5)

        completed = (
            f"CERT|LEAF|{B64}",
            f"CERT|ROOT|{B64}",
            f"CERT|BROKER|{B64}",
            "BROKER|127.0.0.1|8883|localhost",
            f"TOPICS|{TENANT}|{PEER}|{OTHER}",
            f"COMMIT|{DIGEST}",
        )
        self.assert_result(f"END|{DIGEST}", -5, previous=completed)


if __name__ == "__main__":
    unittest.main()
