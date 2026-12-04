import subprocess
import tempfile
import unittest
import warnings
from pathlib import Path
from xml.etree import ElementTree as ET
from unittest.mock import patch
from zipfile import ZIP_DEFLATED, ZipFile

from verify_release import (
    ANDROID, HEALTH_PERMISSIONS, PRODUCTION_PACKAGE, QA_PACKAGE, check_launcher_label, check_manifest,
    check_signed_apk, check_signed_payload,
)


class SignedAndroidReleaseTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.unsigned = Path(temp.name) / "unsigned.apk"
        self.signed = Path(temp.name) / "signed.apk"
        self.cert = "ac" * 32
        self.contents = [("classes.dex", b"rehearsal"), ("AndroidManifest.xml", b"android")]
        self.write_apk(self.unsigned, self.contents)

    def write_apk(self, path, entries, compression=ZIP_DEFLATED):
        with ZipFile(path, "w", compression=compression) as archive:
            for name, value in entries:
                archive.writestr(name, value)

    def test_allowed_signature_metadata_does_not_change_payload(self):
        self.write_apk(self.signed, list(reversed(self.contents)) + [
            ("META-INF/MANIFEST.MF", b"metadata"), ("META-INF/CERT.SF", b"signature"),
        ])
        check_signed_payload(self.unsigned, self.signed)

    def test_changed_missing_extra_and_duplicate_payload_is_rejected(self):
        for entries, error in (
            ([("classes.dex", b"different"), self.contents[1]], "compiled entry changed"),
            ([self.contents[1]], "missing compiled APK entries"),
            (self.contents + [("classes2.dex", b"extra")], "unexpected entries"),
            (self.contents + [self.contents[0]], "duplicate archive entries"),
        ):
            with self.subTest(error=error), warnings.catch_warnings():
                warnings.simplefilter("ignore", UserWarning)
                self.write_apk(self.signed, entries)
                with self.assertRaisesRegex(ValueError, error):
                    check_signed_payload(self.unsigned, self.signed)

    def test_apksigner_requires_exactly_one_pinned_certificate_and_alignment(self):
        signer = f"Signer #1 certificate SHA-256 digest: {self.cert.upper()}\n"
        self.write_apk(self.signed, self.contents)
        for report, signature_exit, alignment_exit, error in (
            (signer, 0, 0, None),
            (signer, 1, 0, "signature verification failed"),
            (signer.replace(self.cert.upper(), "a2" * 32), 0, 0, "expected exactly one signer"),
            (signer + signer.replace("#1", "#2"), 0, 0, "expected exactly one signer"),
            (signer, 0, 1, "ZIP alignment check"),
        ):
            results = [subprocess.CompletedProcess([], signature_exit, stdout=report),
                       subprocess.CompletedProcess([], alignment_exit)]
            with self.subTest(error=error), patch("verify_release.subprocess.run", side_effect=results) as run:
                if error:
                    with self.assertRaisesRegex(ValueError, error):
                        check_signed_apk(self.unsigned, self.signed, self.cert, "apksigner", "zipalign")
                else:
                    check_signed_apk(self.unsigned, self.signed, self.cert, "apksigner", "zipalign")
                    self.assertEqual(run.call_args.args[0], ["zipalign", "-c", "-P", "16", "4", self.signed])


class AndroidFixtureManifestTest(unittest.TestCase):
    def manifest(self, package, *, shared_user="", authority=None):
        permissions = "".join(f'<uses-permission android:name="{name}"/>' for name in sorted(HEALTH_PERMISSIONS))
        return f'''<manifest xmlns:android="http://schemas.android.com/apk/res/android" package="{package}" {shared_user}>
            <uses-permission android:name="android.permission.INTERNET"/>{permissions}
            <queries>
                <package android:name="com.google.android.apps.healthdata"/>
            </queries>
            <application android:allowBackup="false" android:fullBackupContent="false" android:usesCleartextTraffic="false"
                         android:dataExtractionRules="@xml/no_health_backup">
                <provider android:name="androidx.startup.InitializationProvider"
                    android:authorities="{authority or package + '.androidx-startup'}"/>
                <activity android:name="org.fitnesslog.health.PrivacyActivity" android:exported="true">
                    <intent-filter>
                        <action android:name="androidx.health.ACTION_SHOW_PERMISSIONS_RATIONALE"/>
                    </intent-filter>
                </activity>
                <activity-alias android:name="org.fitnesslog.health.ViewPermissionUsageActivity" android:exported="true"
                    android:targetActivity="org.fitnesslog.health.PrivacyActivity"
                    android:permission="android.permission.START_VIEW_PERMISSION_USAGE">
                    <intent-filter>
                        <action android:name="android.intent.action.VIEW_PERMISSION_USAGE"/>
                        <category android:name="android.intent.category.HEALTH_PERMISSIONS"/>
                    </intent-filter>
                </activity-alias>
            </application>
        </manifest>'''

    def test_package_and_label_checks_keep_default_and_qa_artifacts_distinct(self):
        for package, qa, label in ((PRODUCTION_PACKAGE, False, "Fitness Log Sync"),
                                   (QA_PACKAGE, True, "Fitness Log Sync QA")):
            with self.subTest(package=package):
                xml = self.manifest(package)
                badging = f"application-label:'{label}'\n"
                check_manifest(xml, "fixture", "@xml/no_health_backup", qa=qa)
                check_launcher_label(badging, qa=qa)
                with self.assertRaisesRegex(ValueError, "wrong package"):
                    check_manifest(xml, "fixture", "@xml/no_health_backup", qa=not qa)
                with self.assertRaisesRegex(ValueError, "unexpected application label"):
                    check_launcher_label(badging, qa=not qa)

    def test_qa_cannot_share_the_production_uid_or_initialization_authority(self):
        for xml, error in (
            (self.manifest(QA_PACKAGE, shared_user=f'android:sharedUserId="{PRODUCTION_PACKAGE}"'), "shared Android storage"),
            (self.manifest(QA_PACKAGE, authority=PRODUCTION_PACKAGE + ".androidx-startup"), "initialization provider"),
        ):
            with self.subTest(error=error), self.assertRaisesRegex(ValueError, error):
                check_manifest(xml, "fixture", "@xml/no_health_backup", qa=True)

    def assert_entry_point_rejected(self, edit, expected):
        for package, qa in ((PRODUCTION_PACKAGE, False), (QA_PACKAGE, True)):
            with self.subTest(package=package, expected=expected):
                manifest = ET.fromstring(self.manifest(package))
                edit(manifest)
                with self.assertRaisesRegex(ValueError, expected):
                    check_manifest(ET.tostring(manifest), "fixture", "@xml/no_health_backup", qa=qa)

    def test_requires_official_provider_package_query(self):
        def remove(manifest):
            manifest.remove(manifest.find("queries"))

        def wrong_package(manifest):
            manifest.find("queries/package").set(ANDROID + "name", "com.example.healthdata")

        for edit in (remove, wrong_package):
            self.assert_entry_point_rejected(edit, "official Health Connect provider package query")

    def test_legacy_provider_can_open_exported_rationale(self):
        cases = (
            ("application/activity", "exported", "false", "exported Health Connect rationale activity"),
            ("application/activity", "enabled", "false", "exported Health Connect rationale activity"),
            ("application", "permission", "com.example.RESTRICTED", "exported Health Connect rationale activity"),
            ("application/activity", "permission", "com.example.RESTRICTED", "exported Health Connect rationale activity"),
            ("application/activity/intent-filter/action", "name", "com.example.OTHER",
             "Android 13 Health Connect rationale action"),
        )
        for path, attribute, value, error in cases:
            self.assert_entry_point_rejected(lambda xml: xml.find(path).set(ANDROID + attribute, value), error)
        self.assert_entry_point_rejected(lambda xml: xml.find("application").remove(xml.find("application/activity")),
                                         "exported Health Connect rationale activity")

    def test_modern_provider_has_protected_rationale_alias(self):
        cases = (
            ("", "exported", "false", "exported Health Connect alias targeting"),
            ("", "enabled", "false", "exported Health Connect alias targeting"),
            ("", "targetActivity", "org.fitnesslog.health.MainActivity", "exported Health Connect alias targeting"),
            ("", "permission", "android.permission.INTERNET", "must require START_VIEW_PERMISSION_USAGE"),
            ("/intent-filter/action", "name", "com.example.OTHER", "permission usage action and category"),
            ("/intent-filter/category", "name", "android.intent.category.DEFAULT", "permission usage action and category"),
        )
        for path, attribute, value, error in cases:
            self.assert_entry_point_rejected(
                lambda xml: xml.find("application/activity-alias" + path).set(ANDROID + attribute, value), error,
            )

        def split_filter(xml):
            alias = xml.find("application/activity-alias")
            combined = alias.find("intent-filter")
            category = combined.find("category")
            combined.remove(category)
            ET.SubElement(alias, "intent-filter").append(category)

        self.assert_entry_point_rejected(split_filter, "permission usage action and category")
        self.assert_entry_point_rejected(
            lambda xml: xml.find("application/activity-alias").attrib.pop(ANDROID + "permission"),
            "must require START_VIEW_PERMISSION_USAGE",
        )
        self.assert_entry_point_rejected(lambda xml: xml.find("application").remove(xml.find("application/activity-alias")),
                                         "exported Health Connect alias targeting")

    def test_application_cannot_disable_both_provider_entry_points(self):
        self.assert_entry_point_rejected(lambda xml: xml.find("application").set(ANDROID + "enabled", "false"),
                                         "Health Connect permission entry points are disabled")
