import tempfile
import unittest
from pathlib import Path
from check_bootloader_margin import derive_limits, parse_size


class FirmwareSizeGuardTests(unittest.TestCase):
    def test_parse_size_suffixes(self):
        self.assertEqual(parse_size("2M"), 0x200000)
        self.assertEqual(parse_size("64K"), 0x10000)
        self.assertEqual(parse_size("0x8000"), 0x8000)

    def test_limits_are_derived_from_project_configuration(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "sdkconfig").write_text(
                'CONFIG_IDF_TARGET="esp32"\n'
                "CONFIG_PARTITION_TABLE_OFFSET=0x8000\n"
                "CONFIG_BOOTLOADER_OFFSET_IN_FLASH=0x1000\n",
                encoding="utf-8",
            )
            (root / "partitions.csv").write_text(
                "# Name, Type, SubType, Offset, Size, Flags\n"
                "factory, app, factory, 0x20000, 2M,\n",
                encoding="utf-8",
            )
            self.assertEqual(
                derive_limits(root / "sdkconfig", root / "partitions.csv"),
                (0x7000, 0x200000),
            )

    def test_requires_bootloader_offset_from_sdkconfig(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "sdkconfig").write_text(
                'CONFIG_IDF_TARGET="esp32"\n'
                "CONFIG_PARTITION_TABLE_OFFSET=0x8000\n",
                encoding="utf-8",
            )
            (root / "partitions.csv").write_text(
                "factory, app, factory, 0x20000, 2M,\n",
                encoding="utf-8",
            )
            with self.assertRaisesRegex(
                ValueError, "CONFIG_BOOTLOADER_OFFSET_IN_FLASH"
            ):
                derive_limits(root / "sdkconfig", root / "partitions.csv")

    def test_rejects_non_classic_esp32(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "sdkconfig").write_text(
                'CONFIG_IDF_TARGET="esp32s3"\n'
                "CONFIG_PARTITION_TABLE_OFFSET=0x8000\n",
                encoding="utf-8",
            )
            (root / "partitions.csv").write_text(
                "factory, app, factory, 0x20000, 2M,\n",
                encoding="utf-8",
            )
            with self.assertRaisesRegex(ValueError, "classic ESP32"):
                derive_limits(root / "sdkconfig", root / "partitions.csv")


if __name__ == "__main__":
    unittest.main()
