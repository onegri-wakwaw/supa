import tempfile
import unittest
from pathlib import Path

from validate_profile import validate


LAB_CONFIG = """CONFIG_IDF_TARGET="esp32"
CONFIG_PARTITION_TABLE_CUSTOM=y
CONFIG_SUPA_PROFILE_LAB_SAFE=y
# CONFIG_SECURE_FLASH_ENC_ENABLED is not set
# CONFIG_SECURE_FLASH_REQUIRE_ALREADY_ENABLED is not set
# CONFIG_SECURE_BOOT_V2_ENABLED is not set
# CONFIG_NVS_ENCRYPTION is not set
# CONFIG_NVS_SEC_KEY_PROTECT_USING_FLASH_ENC is not set
# CONFIG_ESP_WIFI_NVS_ENABLED is not set
# CONFIG_BT_NIMBLE_NVS_PERSIST is not set
CONFIG_LOG_MAXIMUM_LEVEL=3
CONFIG_LOG_DEFAULT_LEVEL_INFO=y
"""


BLE_LAB_CONFIG = """CONFIG_IDF_TARGET="esp32"
CONFIG_PARTITION_TABLE_CUSTOM=y
# CONFIG_SUPA_PROFILE_LAB_SAFE is not set
CONFIG_BT_ENABLED=y
CONFIG_BT_NIMBLE_ENABLED=y
CONFIG_ESP_PROTOCOMM_SUPPORT_SECURITY_VERSION_2=y
CONFIG_NETWORK_PROV_BLE_FORCE_ENCRYPTION=y
# CONFIG_SECURE_FLASH_ENC_ENABLED is not set
# CONFIG_SECURE_FLASH_REQUIRE_ALREADY_ENABLED is not set
# CONFIG_SECURE_BOOT_V2_ENABLED is not set
# CONFIG_NVS_ENCRYPTION is not set
# CONFIG_NVS_SEC_KEY_PROTECT_USING_FLASH_ENC is not set
CONFIG_SUPA_SEC2_USERNAME="wifiprov"
"""


class ProfileValidationTests(unittest.TestCase):
    def _fixture(self, config=LAB_CONFIG, partitions="nvs,data,nvs,0x9000,0x6000,\nphy_init,data,phy,0xf000,0x1000,\nfactory,app,factory,0x20000,2M,\n"):
        temp = tempfile.TemporaryDirectory()
        root = Path(temp.name)
        sdk = root / "sdkconfig"
        csv = root / "partitions.csv"
        sdk.write_text(config, encoding="utf-8")
        csv.write_text(partitions, encoding="utf-8")
        self.addCleanup(temp.cleanup)
        return sdk, csv

    def test_accepts_lab_safe_config_and_plaintext_partition_layout(self):
        sdk, csv = self._fixture()
        validate("lab-safe", sdk, csv)

    def test_rejects_lab_profile_with_flash_encryption(self):
        sdk, csv = self._fixture(LAB_CONFIG.replace(
            "# CONFIG_SECURE_FLASH_ENC_ENABLED is not set",
            "CONFIG_SECURE_FLASH_ENC_ENABLED=y"))
        with self.assertRaisesRegex(ValueError, "CONFIG_SECURE_FLASH_ENC_ENABLED"):
            validate("lab-safe", sdk, csv)

    def test_rejects_lab_profile_with_nvs_keys_partition(self):
        sdk, csv = self._fixture(partitions="nvs_keys,data,nvs_keys,0xf000,0x1000,encrypted\n")
        with self.assertRaisesRegex(ValueError, "nvs_keys"):
            validate("lab-safe", sdk, csv)

    def test_rejects_missing_profile_marker(self):
        sdk, csv = self._fixture(LAB_CONFIG.replace(
            "CONFIG_SUPA_PROFILE_LAB_SAFE=y",
            "# CONFIG_SUPA_PROFILE_LAB_SAFE is not set"))
        with self.assertRaisesRegex(ValueError, "CONFIG_SUPA_PROFILE_LAB_SAFE"):
            validate("lab-safe", sdk, csv)

    def test_accepts_ble_provisioning_lab_config(self):
        sdk, csv = self._fixture(BLE_LAB_CONFIG)
        validate("ble-provisioning-lab", sdk, csv)

    def test_rejects_ble_provisioning_lab_without_security2(self):
        sdk, csv = self._fixture(BLE_LAB_CONFIG.replace(
            "CONFIG_ESP_PROTOCOMM_SUPPORT_SECURITY_VERSION_2=y",
            "# CONFIG_ESP_PROTOCOMM_SUPPORT_SECURITY_VERSION_2 is not set"))
        with self.assertRaisesRegex(ValueError, "SECURITY_VERSION_2"):
            validate("ble-provisioning-lab", sdk, csv)

    def test_rejects_ble_provisioning_lab_with_flash_encryption(self):
        sdk, csv = self._fixture(BLE_LAB_CONFIG.replace(
            "# CONFIG_SECURE_FLASH_ENC_ENABLED is not set",
            "CONFIG_SECURE_FLASH_ENC_ENABLED=y"))
        with self.assertRaisesRegex(ValueError, "CONFIG_SECURE_FLASH_ENC_ENABLED"):
            validate("ble-provisioning-lab", sdk, csv)

    def test_rejects_ble_provisioning_lab_with_nvs_keys_partition(self):
        sdk, csv = self._fixture(
            BLE_LAB_CONFIG,
            partitions="nvs_keys,data,nvs_keys,0xf000,0x1000,encrypted\n")
        with self.assertRaisesRegex(ValueError, "nvs_keys"):
            validate("ble-provisioning-lab", sdk, csv)

    def test_rejects_ble_provisioning_lab_with_reference_client_username_mismatch(self):
        sdk, csv = self._fixture(BLE_LAB_CONFIG.replace(
            'CONFIG_SUPA_SEC2_USERNAME="wifiprov"',
            'CONFIG_SUPA_SEC2_USERNAME="supa-m521"'))
        with self.assertRaisesRegex(ValueError, "CONFIG_SUPA_SEC2_USERNAME"):
            validate("ble-provisioning-lab", sdk, csv)


if __name__ == "__main__":
    unittest.main()
