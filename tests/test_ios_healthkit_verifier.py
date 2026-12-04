"""Check signed-artifact preflight logic with synthetic bundles and metadata."""

from datetime import datetime, timedelta, timezone
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
import hashlib
import json
import os
from pathlib import Path
import plistlib
import runpy
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch


VERIFIER = Path(__file__).resolve().parents[1] / "tools" / "verify-ios-healthkit.py"
verify = runpy.run_path(str(VERIFIER))
VerificationError = verify["VerificationError"]
APP_ID = verify["APP_ID"]
TEAM_ID = verify["TEAM_ID"]
HEALTHKIT = verify["HEALTHKIT"]
BACKGROUND = verify["BACKGROUND"]
DEBUGGABLE = verify["DEBUGGABLE"]

NOW = datetime(2030, 2, 1, tzinfo=timezone.utc)
BUNDLE_ID = "com.example.healthkit.fixture"
INFO = {
    "DTPlatformName": "iphoneos", "CFBundleSupportedPlatforms": ["iPhoneOS"], "CFBundlePackageType": "APPL",
    "CFBundleIdentifier": BUNDLE_ID, "CFBundleExecutable": "Fixture",
}
CERTIFICATE = b"synthetic-app-signing-leaf"
DEVICE = "synthetic-private-provisioning-identifier"
SIGNED = {
    APP_ID: f"FixturePrefix.{BUNDLE_ID}", TEAM_ID: "FixtureTeam", HEALTHKIT: True, BACKGROUND: True, DEBUGGABLE: True,
}
PROFILE = {
    "ApplicationIdentifierPrefix": ["FixturePrefix"], "TeamIdentifier": ["FixtureTeam"], "Platform": ["iOS"],
    "ProvisionedDevices": [DEVICE],
    "ExpirationDate": (NOW + timedelta(days=1)).replace(tzinfo=None),
    "DeveloperCertificates": [b"another-synthetic-leaf", CERTIFICATE], "Entitlements": SIGNED,
}


class ProfileChecks(unittest.TestCase):
    def check(self, profile=PROFILE, signed=SIGNED, certificate=CERTIFICATE):
        return verify["check_profile"](profile, signed, BUNDLE_ID, certificate, now=NOW)

    def test_device_bundle_metadata_and_optional_identifier(self):
        data = plistlib.dumps(INFO, fmt=plistlib.FMT_BINARY)
        decoded = verify["load_plist"](data, "Unreadable Info.plist.")
        self.assertEqual(verify["check_bundle_info"](decoded, BUNDLE_ID), (BUNDLE_ID, "Fixture"))
        self.assertEqual(verify["check_bundle_info"](decoded), (BUNDLE_ID, "Fixture"))
        with self.assertRaisesRegex(VerificationError, "requested bundle ID"):
            verify["check_bundle_info"](decoded, "com.example.other")
        for fields in (
            {"DTPlatformName": "iphonesimulator"}, {"CFBundleSupportedPlatforms": ["MacOSX"]},
            {"CFBundleExecutable": "../unrelated"}, {"CFBundleIdentifier": "wrong.*"},
        ):
            with self.subTest(fields=fields), self.assertRaises(VerificationError):
                verify["check_bundle_info"]({**decoded, **fields})
        for data in (b"invalid plist", plistlib.dumps(["invalid top-level shape"])):
            with self.assertRaisesRegex(VerificationError, "Unreadable Info.plist"):
                verify["load_plist"](data, "Unreadable Info.plist.")

    def test_development_and_ad_hoc_allow_legacy_prefix_different_from_team(self):
        self.assertEqual(self.check(), "development")
        signed = {**SIGNED, DEBUGGABLE: False}
        self.assertEqual(self.check({**PROFILE, "Entitlements": signed}, signed), "Ad Hoc")
        signed.pop(DEBUGGABLE)
        self.assertEqual(self.check({**PROFILE, "Entitlements": signed}, signed), "Ad Hoc")

    def test_rejects_expired_non_ios_store_and_all_device_profiles(self):
        for profile in (
            {**PROFILE, "ExpirationDate": NOW}, {**PROFILE, "ExpirationDate": None},
            {**PROFILE, "Platform": ["OSX"]}, {**PROFILE, "ProvisionedDevices": []},
            {**PROFILE, "ProvisionsAllDevices": True},
        ):
            with self.subTest(profile=tuple(profile)), self.assertRaises(VerificationError):
                self.check(profile)
        app_store = {**PROFILE}
        del app_store["ProvisionedDevices"]
        with self.assertRaisesRegex(VerificationError, "registered test devices"):
            self.check(app_store)

    def test_rejects_missing_entitlements_and_scope_mismatches_without_leaking_values(self):
        for key in (HEALTHKIT, BACKGROUND):
            for value in (False, None, 1):
                with self.subTest(key=key, value=value):
                    with self.assertRaisesRegex(VerificationError, "app signature"):
                        self.check(signed={**SIGNED, key: value})
                    with self.assertRaisesRegex(VerificationError, "embedded profile must authorize"):
                        self.check({**PROFILE, "Entitlements": {**SIGNED, key: value}})

        invalid_profiles = (
            {**PROFILE, "Entitlements": {**SIGNED, APP_ID: "FixturePrefix.com.example.*"}},
            {**PROFILE, "Entitlements": {**SIGNED, TEAM_ID: "unrelated-team"}},
            {**PROFILE, "ApplicationIdentifierPrefix": ["unrelated-prefix"]},
            {**PROFILE, "TeamIdentifier": ["unrelated-team"]},
            {**PROFILE, "DeveloperCertificates": [b"unrelated-certificate"]},
        )
        for profile in invalid_profiles:
            with self.assertRaises(VerificationError) as caught:
                self.check(profile)
            self.assertNotRegex(str(caught.exception), "Fixture|unrelated|synthetic")
        with self.assertRaisesRegex(VerificationError, "debugger entitlement"):
            self.check(signed={**SIGNED, DEBUGGABLE: False})
        wrong_scope = {**SIGNED, APP_ID: "FixturePrefix.com.example.other"}
        with self.assertRaisesRegex(VerificationError, "explicit App ID"):
            self.check({**PROFILE, "Entitlements": wrong_scope}, wrong_scope)

    def test_local_readiness_matches_a_real_identity_fingerprint_to_the_profile_certificate(self):
        usable = verify["locally_signable_profiles"]
        signer = hashlib.sha1(CERTIFICATE, usedforsecurity=False).hexdigest().encode("ascii")
        wrong_scope = {**PROFILE, "Entitlements": {**SIGNED, APP_ID: "FixturePrefix.com.example.unrelated"}}
        without_background = {**PROFILE, "Entitlements": {**SIGNED, BACKGROUND: False}}
        expired = {**PROFILE, "ExpirationDate": NOW}
        self.assertEqual(usable([wrong_scope, expired, without_background, PROFILE], {signer}, BUNDLE_ID, now=NOW), [PROFILE])
        with self.assertRaisesRegex(VerificationError, "No cached, unexpired, device-scoped profile"):
            usable([wrong_scope, expired, without_background], {signer}, BUNDLE_ID, now=NOW)
        with self.assertRaisesRegex(VerificationError, "No valid local signing identity"):
            usable([PROFILE], set(), BUNDLE_ID, now=NOW)
        identity_listing = f'  1) {signer.decode().upper()} "Apple Development: synthetic redaction marker"\n'
        with patch.dict(verify["local_signing_identities"].__globals__, {"tool": lambda *a, **k: identity_listing.encode()}):
            self.assertEqual(verify["local_signing_identities"](), {signer})


def phone(*, identifier=DEVICE, paired=True, enabled=True, connected=True, reality="physical", legacy=False):
    hardware = {"deviceType": "iPhone", "udid": identifier, "reality": reality}
    connection = {"pairingState": "paired" if paired else "unpaired"}
    outcome = "connected" if connected else "disconnected"
    developer = "enabled" if enabled else "disabled"
    if legacy:
        return {"identifier": "synthetic-private-CoreDevice-id", "hardwareProperties": hardware,
                "connectionProperties": {**connection, "tunnelState": outcome},
                "deviceProperties": {"developerModeStatus": developer}}
    return {"identifier": "synthetic-private-CoreDevice-id", "properties": {
        "hardware": hardware, "connection": {**connection, "state": outcome},
        "state": {"developerModeStatus": {developer: {"mode": 1}}},
    }}


class CoreDeviceChecks(unittest.TestCase):
    def check_phone(self, *rows, profile=PROFILE):
        decoded = verify["core_device_rows"](json.dumps({"result": {"devices": rows}}).encode())
        verify["verify_provisioned_phone"]([profile], decoded)

    def test_supports_current_and_legacy_discovery_only_for_the_hardware_provisioning_identifier(self):
        self.check_phone(phone(identifier=DEVICE.upper()))
        self.check_phone(phone(legacy=True))
        row = phone(identifier="unrelated-hardware", legacy=False)
        row["identifier"] = DEVICE
        with self.assertRaisesRegex(VerificationError, "No physical iPhone listed"):
            self.check_phone(row, phone(reality="simulated"))

    def test_all_conditions_must_belong_to_one_registered_physical_phone(self):
        with self.assertRaisesRegex(VerificationError, "paired physical iPhone"):
            self.check_phone(phone(paired=False))
        with self.assertRaisesRegex(VerificationError, "Developer Mode enabled"):
            self.check_phone(phone(enabled=False))
        another = "synthetic-other-provisioning-identifier"
        profile = {**PROFILE, "ProvisionedDevices": [DEVICE, another]}
        with self.assertRaisesRegex(VerificationError, "connected development tunnel"):
            self.check_phone(phone(connected=False), phone(identifier=another, enabled=False), profile=profile)
        self.check_phone(phone(connected=False), phone(identifier=another), profile=profile)

    def test_unknown_current_schema_does_not_borrow_legacy_connection_or_developer_mode(self):
        row = {**phone(legacy=True), **phone(connected=False, enabled=False)}
        for invalid in ({"unknown": {}}, {"enabled": None}):
            row["properties"]["state"]["developerModeStatus"] = invalid
            with self.assertRaisesRegex(VerificationError, "Developer Mode enabled"):
                self.check_phone(row)
        row["properties"]["state"]["developerModeStatus"] = {"enabled": {"mode": 1}}
        del row["properties"]["connection"]["state"]
        with self.assertRaisesRegex(VerificationError, "connected development tunnel"):
            self.check_phone(row)
        for invalid in (b"synthetic-private-provisioning-identifier", b'{"result":{"devices":[null]}}'):
            with self.assertRaisesRegex(VerificationError, "Could not read the Xcode CoreDevice inventory") as caught:
                verify["core_device_rows"](invalid)
            self.assertNotIn(DEVICE, str(caught.exception))

    def test_device_allowlist_must_come_from_a_profile_with_a_local_identity(self):
        signer = hashlib.sha1(CERTIFICATE, usedforsecurity=False).hexdigest().encode("ascii")
        unrelated_phone = {**PROFILE, "ProvisionedDevices": ["other-provisioned-phone"]}
        no_local_identity = {**PROFILE, "DeveloperCertificates": [b"another synthetic leaf without its private key"]}
        profiles = verify["locally_signable_profiles"]([unrelated_phone, no_local_identity], {signer}, BUNDLE_ID, now=NOW)
        with self.assertRaisesRegex(VerificationError, "No physical iPhone listed"):
            verify["verify_provisioned_phone"](profiles, [phone()])

    def test_local_cli_redacts_all_discovery_and_signing_identifiers(self):
        signer = hashlib.sha1(CERTIFICATE, usedforsecurity=False).hexdigest().encode("ascii")
        args = ["--local-readiness", "--bundle-id", BUNDLE_ID]
        for connected in (False, True):
            output, error = StringIO(), StringIO()
            with patch.dict(verify["main"].__globals__, {
                "require_macos": lambda: None,
                "cached_profiles": lambda _: [PROFILE],
                "local_signing_identities": lambda: {signer},
                "local_core_devices": lambda: [phone(connected=connected)],
            }), redirect_stdout(output), redirect_stderr(error):
                self.assertEqual(verify["main"](args), 0 if connected else 1)
            combined = output.getvalue() + error.getvalue()
            self.assertIn("readiness passed" if connected else "connected development tunnel", combined)
            for value in (DEVICE, BUNDLE_ID, "FixtureTeam", "CoreDevice-id", signer.decode()):
                self.assertNotIn(value, combined)


def writer_info(writer):
    info = {**INFO, "CFBundleDisplayName": writer.label,
            "NSHealthUpdateUsageDescription": "Write synthetic measurements on a dedicated test device."}
    if writer.marker is not None:
        info["FitnessFixtureWriter"] = writer.marker
    return info


class FixtureWriterChecks(unittest.TestCase):
    def test_writer_roles_identify_the_three_shipped_targets_and_write_only_metadata(self):
        writers = verify["WRITERS"]
        expected = {
            "sleep-a": ("FitnessSleepWriterA", "Fitness QA Sleep A", "A", "fixturewriter.a"),
            "sleep-b": ("FitnessSleepWriterB", "Fitness QA Sleep B", "B", "fixturewriter.b"),
            "body-mass": ("FitnessBodyMassWriter", "Fitness QA Body Mass", None, "fixturewriter.bodymass"),
        }
        self.assertEqual(set(writers), set(expected))
        for key, (target, label, marker, bundle_suffix) in expected.items():
            writer = writers[key]
            with self.subTest(role=key):
                self.assertEqual((writer.target, writer.label, writer.marker), (target, label, marker))
                self.assertEqual(writer.bundle_id, f"org.example.fitnesslog.health.{bundle_suffix}")
                self.assertEqual(writer.archive_name, f"{target}.xcarchive")
                verify["check_writer_info"](writer_info(writer), writer)

    def test_rejects_mismatched_writer_roles_read_purposes_and_url_registrations(self):
        writers = verify["WRITERS"]
        invalid_fields = (
            {"CFBundleDisplayName": "Fitness Log QA"},
            {"FitnessFixtureWriter": "B"},
            {"NSHealthUpdateUsageDescription": " \n "},
            {"NSHealthShareUsageDescription": "Read samples."},
            {"CFBundleURLTypes": []},
        )
        original = writer_info(writers["sleep-a"])
        for fields in invalid_fields:
            with self.subTest(fields=fields), self.assertRaises(VerificationError):
                verify["check_writer_info"]({**original, **fields}, writers["sleep-a"])
        with self.assertRaises(VerificationError):
            verify["check_writer_info"](writer_info(writers["sleep-b"]), writers["sleep-a"])
        with self.assertRaises(VerificationError):
            verify["check_writer_info"]({**writer_info(writers["body-mass"]), "FitnessFixtureWriter": "A"},
                                        writers["body-mass"])

    def test_writer_signatures_require_healthkit_and_cannot_enable_background_delivery(self):
        writer = verify["WRITERS"]["body-mass"]
        limited = {key: value for key, value in SIGNED.items() if key != BACKGROUND}
        profile = {**PROFILE, "Entitlements": limited}
        check = verify["check_profile"]
        self.assertEqual(check(profile, limited, BUNDLE_ID, CERTIFICATE, now=NOW, writer=writer), "development")
        self.assertEqual(check(PROFILE, limited, BUNDLE_ID, CERTIFICATE, now=NOW, writer=writer), "development")
        for background in (True, False):
            with self.subTest(background=background), self.assertRaises(VerificationError):
                check(PROFILE, {**limited, BACKGROUND: background}, BUNDLE_ID, CERTIFICATE, now=NOW, writer=writer)
        with self.assertRaises(VerificationError):
            check(profile, {**limited, HEALTHKIT: False}, BUNDLE_ID, CERTIFICATE, now=NOW, writer=writer)
        with self.assertRaises(VerificationError):
            check({**profile, "Entitlements": {**limited, HEALTHKIT: False}}, limited, BUNDLE_ID, CERTIFICATE,
                  now=NOW, writer=writer)
        with self.assertRaises(VerificationError):
            check(profile, limited, BUNDLE_ID, CERTIFICATE, now=NOW)

    def test_local_readiness_uses_writer_app_id_and_identity_without_requiring_background_delivery(self):
        limited = {key: value for key, value in SIGNED.items() if key != BACKGROUND}
        profile = {**PROFILE, "Entitlements": limited}
        wrong_scope = {**profile, "Entitlements": {**limited, APP_ID: "FixturePrefix.com.example.other-writer"}}
        wrong_signer = {**profile, "DeveloperCertificates": [b"fixture that is not locally signable"]}
        signer = hashlib.sha1(CERTIFICATE, usedforsecurity=False).hexdigest().encode("ascii")
        args = ["--local-readiness", "--writer", "sleep-b", "--bundle-id", BUNDLE_ID]
        for profiles, expected in (([wrong_scope, wrong_signer], 1),
                                   ([wrong_scope, wrong_signer, profile], 0), ([PROFILE], 0)):
            with self.subTest(profiles=len(profiles), expected=expected), patch.dict(verify["main"].__globals__, {
                "require_macos": lambda: None,
                "cached_profiles": lambda _: profiles,
                "local_signing_identities": lambda: {signer},
                "local_core_devices": lambda: [phone()],
            }), redirect_stdout(StringIO()) as output, redirect_stderr(StringIO()) as error:
                self.assertEqual(verify["main"](args), expected)
            messages = output.getvalue() + error.getvalue()
            self.assertIn("readiness passed" if expected == 0 else "No valid local signing identity", messages)
            for value in (DEVICE, BUNDLE_ID, "FixtureTeam", signer.decode()):
                self.assertNotIn(value, messages)

    def test_writer_cli_requires_explicit_bundle_and_production_identifier_before_archiving(self):
        for args, required in (
            (["--writer", "sleep-a", "Example.app"], "--bundle-id"),
            (["--writer", "body-mass", "--archive-directory", "/unused", "--profile", "/unused.mobileprovision",
              "--bundle-id", BUNDLE_ID], "--production-bundle-id"),
        ):
            with self.subTest(args=args), redirect_stderr(StringIO()) as error, self.assertRaises(SystemExit) as caught:
                verify["main"](args)
            self.assertEqual(caught.exception.code, 2)
            self.assertIn(required, error.getvalue())

    def test_signed_bundle_verification_checks_the_chosen_writer_and_actual_privileges(self):
        writers = verify["WRITERS"]
        selected = writers["sleep-a"]
        signed = {key: value for key, value in SIGNED.items() if key != BACKGROUND}
        with TemporaryDirectory() as directory:
            app = Path(directory) / "Fixture.app"
            app.mkdir()
            (app / INFO["CFBundleExecutable"]).write_bytes(b"mock compiled arm64 executable")
            (app / "Info.plist").write_bytes(plistlib.dumps(writer_info(selected)))

            def fake_architecture(*command, **_):
                self.assertEqual(command[-1], app.resolve() / INFO["CFBundleExecutable"])
                return {"lipo": b"arm64", "vtool": b"platform IOS\n"}[command[1]]

            with patch.dict(verify["verify_bundle"].__globals__, {
                "require_macos": lambda: None,
                "tool": fake_architecture,
                "verify_signature": lambda _: None,
                "signed_entitlements": lambda _: signed,
                "read_profile": lambda _: PROFILE,
                "signing_certificate": lambda _: CERTIFICATE,
                "local_core_devices": lambda: [phone()],
            }):
                check = verify["verify_bundle"]
                self.assertEqual(check(app, BUNDLE_ID, check_device=True, writer=selected), "development")
                with self.assertRaises(VerificationError):
                    check(app, BUNDLE_ID, writer=writers["sleep-b"])
                signed[BACKGROUND] = True
                with self.assertRaises(VerificationError):
                    check(app, BUNDLE_ID, writer=selected)


class FixtureArchiveChecks(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.selected = self.root / "selected.mobileprovision"
        self.selected.write_bytes(b"synthetic profile envelope")
        self.archive_name = verify["ARCHIVE_NAME"]
        self.bundle_id = "org.example.fitnesslog.health.archivefixture"
        self.team = "FIXTURE123"
        self.profile_id = "12345678-9abc-4def-8012-3456789abcde"
        self.globals = verify["archive_fixture"].__globals__

    def test_selects_an_exact_cached_development_profile_for_the_fixture_id(self):
        entitlements = {**SIGNED, TEAM_ID: self.team, APP_ID: f"FixturePrefix.{self.bundle_id}"}
        candidate = {**PROFILE, "UUID": self.profile_id, "TeamIdentifier": [self.team],
                     "ExpirationDate": datetime.now(timezone.utc) + timedelta(days=1), "Entitlements": entitlements}
        signer = hashlib.sha1(CERTIFICATE, usedforsecurity=False).hexdigest().encode("ascii")
        installed = self.root / "cached.mobileprovision"
        installed.write_bytes(b"other profile contents")
        with patch.dict(self.globals, {"read_profile": lambda _: candidate,
                                       "local_signing_identities": lambda: {signer},
                                       "cached_profile_paths": lambda _: [installed]}):
            with self.assertRaisesRegex(VerificationError, "absent from the local Xcode provisioning cache"):
                verify["archive_profile"](self.selected, self.bundle_id)
            installed.write_bytes(self.selected.read_bytes())
            self.assertEqual(verify["archive_profile"](self.selected, self.bundle_id),
                             (self.selected.read_bytes(), self.team, self.profile_id))
            with self.assertRaisesRegex(VerificationError, "No cached, unexpired, device-scoped profile"):
                verify["archive_profile"](self.selected, "org.example.unrelated")
            entitlements[DEBUGGABLE] = False
            with self.assertRaisesRegex(VerificationError, "requires a device-scoped development profile"):
                verify["archive_profile"](self.selected, self.bundle_id)

    def test_fixture_metadata_does_not_claim_the_installed_apps_url_scheme(self):
        source = self.root / "app-source"
        (source / "Sources").mkdir(parents=True)
        (source / "project.yml").write_text("synthetic project", encoding="utf-8")
        (source / "Sources" / "Fixture.swift").write_text("synthetic app", encoding="utf-8")
        workspace = self.root / "workspace"
        workspace.mkdir()
        generated = {"CFBundleDisplayName": "Fitness Log", "CFBundleURLTypes": [{"scheme": "fitnesslog"}],
                     "NSHealthShareUsageDescription": "fixture health reason"}

        def fake_generate(*command, cwd, **_):
            self.assertEqual(command, ("xcodegen", "generate", "--no-env"))
            (cwd / "Info.plist").write_bytes(plistlib.dumps(generated))

        with patch.dict(self.globals, {"tool": fake_generate}):
            verify["generate_fixture_project"](source, workspace)
        self.assertEqual(plistlib.loads((workspace / "Info.plist").read_bytes()), {
            "CFBundleDisplayName": "Fitness Log QA", "NSHealthShareUsageDescription": "fixture health reason",
        })
        self.assertFalse((source / "Info.plist").exists())

    def test_archive_rejects_the_installed_production_bundle_before_signing(self):
        output = self.root / "would-replace-production"
        args = ["--archive-directory", str(output), "--bundle-id", self.bundle_id,
                "--profile", str(self.selected), "--production-bundle-id", self.bundle_id.upper()]

        def unexpected(*_, **__):
            self.fail("A matching production bundle must stop before profile lookup or Xcode.")

        error = StringIO()
        with patch.dict(self.globals, {"require_macos": lambda: None, "archive_profile": unexpected,
                                      "generate_fixture_project": unexpected, "tool": unexpected}), redirect_stderr(error):
            self.assertEqual(verify["main"](args), 1)
        self.assertIn("distinct from the installed production app", error.getvalue())
        self.assertNotIn(self.bundle_id, error.getvalue().casefold())
        self.assertFalse(output.exists())

    def test_manual_archive_checks_the_selected_profile_and_bundle_before_publishing(self):
        profile_data = self.selected.read_bytes()
        output = self.root / "verified-output"
        production_bundle_id = "org.example.synthetic.production"
        args = ["--archive-directory", str(output), "--bundle-id", self.bundle_id,
                "--profile", str(self.selected), "--production-bundle-id", production_bundle_id]
        commands = []
        checked = []
        fixture_info = {"CFBundleDisplayName": "Fitness Log QA"}

        def fake_build(*command, cwd, env, **_):
            commands.append(command)
            self.assertEqual(cwd.parent, self.root.resolve())
            self.assertNotIn("XCODE_XCCONFIG_FILE", env)
            archive = command[command.index("-archivePath") + 1]
            app = archive / "Products/Applications/FitnessLogHealth.app"
            app.mkdir(parents=True)
            (app / "embedded.mobileprovision").write_bytes(profile_data)
            (app / "Info.plist").write_bytes(plistlib.dumps(fixture_info))

        def fake_verify(app, bundle_id, *, writer=None):
            self.assertEqual(app.name, "FitnessLogHealth.app")
            self.assertEqual(bundle_id, self.bundle_id)
            self.assertIsNone(writer)
            checked.append(app)
            return "development"

        with patch.dict(self.globals, {"require_macos": lambda: None,
                   "archive_profile": lambda *_, **__: (self.selected.read_bytes(), self.team, self.profile_id),
                   "generate_fixture_project": lambda *_, **__: None, "tool": fake_build, "verify_bundle": fake_verify}), \
             patch.dict(os.environ, {"XCODE_XCCONFIG_FILE": "/do-not-use.xcconfig"}):
            with redirect_stdout(StringIO()) as success:
                self.assertEqual(verify["main"](args), 0)
            self.assertNotIn(production_bundle_id, success.getvalue())
            self.assertEqual(os.environ["XCODE_XCCONFIG_FILE"], "/do-not-use.xcconfig")
            with self.assertRaisesRegex(VerificationError, "Choose a new archive output directory"):
                verify["archive_fixture"](output, self.bundle_id, self.selected)
            with self.assertRaisesRegex(VerificationError, "Choose a dedicated fixture bundle ID"):
                verify["archive_fixture"](self.root / "default-app", "ORG.EXAMPLE.FITNESSLOG.HEALTH", self.selected)
            profile_data = b"wrong profile from build"
            rejected = self.root / "rejected-output"
            with self.assertRaisesRegex(VerificationError, "exact selected development profile"):
                verify["archive_fixture"](rejected, self.bundle_id, self.selected)
            self.assertFalse(rejected.exists())
            profile_data = self.selected.read_bytes()
            fixture_info["CFBundleURLTypes"] = []
            with self.assertRaisesRegex(VerificationError, "without a shared URL registration"):
                verify["archive_fixture"](rejected, self.bundle_id, self.selected)
            self.assertFalse(rejected.exists())
        self.assertEqual(len(checked), 2)
        self.assertEqual(len(commands), 3)
        self.assertFalse(checked[0].exists())
        self.assertEqual((output.stat().st_mode & 0o777), 0o700)
        self.assertTrue((output / self.archive_name).is_dir())
        command = commands[0]
        for setting in ("CODE_SIGN_STYLE=Manual", "CODE_SIGN_IDENTITY=Apple Development",
                        f"PROVISIONING_PROFILE_SPECIFIER={self.profile_id}", f"DEVELOPMENT_TEAM={self.team}",
                        f"PRODUCT_BUNDLE_IDENTIFIER={self.bundle_id}", "generic/platform=iOS"):
            self.assertIn(setting, command)
        self.assertNotIn("-allowProvisioningUpdates", command)
        self.assertNotIn("-allowProvisioningDeviceRegistration", command)

    def test_writer_archive_rejects_casefolded_production_or_other_writer_ids_before_signing(self):
        writers = verify["WRITERS"]
        output = self.root / "would-replace-another-app"

        def unexpected(*_, **__):
            self.fail("A conflicting bundle must stop before profile lookup or Xcode.")

        with patch.dict(self.globals, {"require_macos": lambda: None, "archive_profile": unexpected, "tool": unexpected}):
            for bundle_id, production_bundle in (
                (self.bundle_id.upper(), self.bundle_id),
                (writers["body-mass"].bundle_id.upper(), self.bundle_id),
            ):
                args = ["--writer", "sleep-a", "--bundle-id", bundle_id, "--production-bundle-id", production_bundle,
                        "--archive-directory", str(output), "--profile", str(self.selected)]
                with self.subTest(bundle_id=bundle_id), redirect_stderr(StringIO()) as error:
                    self.assertEqual(verify["main"](args), 1)
                    self.assertNotIn(bundle_id.casefold(), error.getvalue().casefold())
                    self.assertFalse(output.exists())

    def test_writer_archive_uses_exact_cached_profile_and_role_specific_target(self):
        installed = self.root / "cached.mobileprovision"
        selected_data = self.selected.read_bytes()
        signer = hashlib.sha1(CERTIFICATE, usedforsecurity=False).hexdigest().encode("ascii")
        production = "org.example.synthetic.production"
        for role, expected in verify["WRITERS"].items():
            with self.subTest(role=role):
                bundle_id = expected.bundle_id
                entitlements = {key: value for key, value in SIGNED.items() if key != BACKGROUND}
                entitlements.update({TEAM_ID: self.team, APP_ID: f"FixturePrefix.{bundle_id}"})
                profile = {**PROFILE, "UUID": self.profile_id, "TeamIdentifier": [self.team],
                           "ExpirationDate": datetime.now(timezone.utc) + timedelta(days=1), "Entitlements": entitlements}
                output = self.root / role
                verified_apps = []
                build_commands = []
                embed = selected_data

                def fake_tool(*command, cwd, **options):
                    if Path(command[0]).name == "xcodegen":
                        self.assertIn("--no-env", command)
                        for item in ("project.yml", "Sources", "BodyMassSources"):
                            self.assertTrue((cwd / item).exists())
                        return b""
                    self.assertEqual(command[:2], ("/usr/bin/xcrun", "xcodebuild"))
                    build_commands.append(command)
                    self.assertNotIn("XCODE_XCCONFIG_FILE", options["env"])
                    archive = Path(command[command.index("-archivePath") + 1])
                    self.assertEqual(archive.name, expected.archive_name)
                    product = archive / "Products/Applications" / f"{expected.target}.app"
                    product.mkdir(parents=True)
                    (product / "embedded.mobileprovision").write_bytes(embed)
                    (product / "Info.plist").write_bytes(plistlib.dumps(writer_info(expected)))
                    return b""

                def fake_verify(app, identifier, *, writer=None):
                    self.assertEqual(app.name, f"{expected.target}.app")
                    self.assertEqual(identifier, bundle_id)
                    self.assertEqual(writer, expected)
                    self.assertEqual((app / "embedded.mobileprovision").read_bytes(), selected_data)
                    verified_apps.append(app)
                    return "development"

                with patch.dict(self.globals, {"require_macos": lambda: None,
                        "read_profile": lambda _: profile, "local_signing_identities": lambda: {signer},
                        "cached_profile_paths": lambda _: [installed], "tool": fake_tool, "verify_bundle": fake_verify}), \
                     patch.dict(os.environ, {"XCODE_XCCONFIG_FILE": "/do-not-use.xcconfig"}):
                    archive = verify["archive_fixture"]
                    installed.write_bytes(b"different locally cached profile bytes")
                    with self.assertRaisesRegex(VerificationError, "absent from the local Xcode provisioning cache"):
                        archive(output, bundle_id, self.selected, production_bundle_id=production, writer=expected)
                    self.assertEqual(build_commands, [])
                    installed.write_bytes(selected_data)
                    embed = b"different profile embedded during build"
                    with self.assertRaisesRegex(VerificationError, "exact selected development profile"):
                        archive(output, bundle_id, self.selected, production_bundle_id=production, writer=expected)
                    self.assertFalse(output.exists())
                    self.assertEqual(verified_apps, [])
                    embed = selected_data
                    args = ["--writer", role, "--bundle-id", bundle_id, "--production-bundle-id", production,
                            "--archive-directory", str(output), "--profile", str(self.selected)]
                    with redirect_stdout(StringIO()) as success:
                        self.assertEqual(verify["main"](args), 0)
                    self.assertNotIn(production, success.getvalue())

                self.assertEqual(len(build_commands), 2)
                self.assertEqual(len(verified_apps), 1)
                self.assertTrue((output / expected.archive_name).is_dir())
                command = build_commands[-1]
                self.assertEqual(command[command.index("-project") + 1], "FitnessLogSleepFixtureWriters.xcodeproj")
                self.assertEqual(command[command.index("-scheme") + 1], expected.target)
                for setting in ("CODE_SIGN_STYLE=Manual", f"PROVISIONING_PROFILE_SPECIFIER={self.profile_id}",
                                f"PRODUCT_BUNDLE_IDENTIFIER={bundle_id}", "generic/platform=iOS"):
                    self.assertIn(setting, command)
                self.assertNotIn("-allowProvisioningUpdates", command)
                self.assertNotIn("-allowProvisioningDeviceRegistration", command)


@unittest.skipUnless(sys.platform == "darwin", "Requires Apple command-line tools.")
class NativeRejections(unittest.TestCase):
    def fixture(self, path, *, simulator=False):
        sdk = "iphonesimulator" if simulator else "iphoneos"
        try:
            sdk_path = subprocess.run(["/usr/bin/xcrun", "--sdk", sdk, "--show-sdk-path"], capture_output=True,
                                      text=True, check=True, timeout=30).stdout.strip()
        except (OSError, subprocess.SubprocessError):
            self.skipTest(f"Requires Xcode's {sdk} SDK.")
        app = path / "Fixture.app"
        app.mkdir()
        (app / "Info.plist").write_bytes(plistlib.dumps(INFO))
        source = path / "fixture.c"
        source.write_text("int main(void) { return 0; }\n", encoding="ascii")
        target = "arm64-apple-ios17.0-simulator" if simulator else "arm64-apple-ios17.0"
        subprocess.run(["/usr/bin/xcrun", "--sdk", sdk, "clang", "-target", target, "-isysroot", sdk_path,
                        "-Wl,-no_adhoc_codesign", source, "-o", app / INFO["CFBundleExecutable"]],
                       capture_output=True, check=True, timeout=30)
        return app

    def run_verifier(self, app):
        return subprocess.run([sys.executable, VERIFIER, app, "--bundle-id", BUNDLE_ID],
                              capture_output=True, text=True, timeout=30)

    def test_strict_apple_requirement_accepts_apple_signed_system_fixture(self):
        executable = Path("/usr/bin/true")
        verify["verify_signature"](executable)
        self.assertTrue(verify["signing_certificate"](executable).startswith(b"\x30"))

    def test_unsigned_device_and_locally_ad_hoc_signed_device_do_not_pass(self):
        with TemporaryDirectory() as directory:
            app = self.fixture(Path(directory))
            result = self.run_verifier(app)
            self.assertEqual(result.returncode, 1, result.stderr)
            self.assertIn("Apple-issued signing identity", result.stderr)
            sidecar = app.parent / "synthetic-entitlements.plist"
            sidecar.write_bytes(plistlib.dumps(SIGNED))
            subprocess.run(["/usr/bin/codesign", "--force", "--sign", "-", "--entitlements", sidecar, app],
                           capture_output=True, check=True, timeout=30)
            self.assertEqual(verify["signed_entitlements"](app), SIGNED)
            subprocess.run(["/usr/bin/codesign", "--verify", "--strict", "--test-requirement",
                            f'=identifier "{BUNDLE_ID}"', app],
                           capture_output=True, check=True, timeout=30)
            result = self.run_verifier(app)
            self.assertEqual(result.returncode, 1, result.stderr)
            self.assertIn("Apple-issued signing identity", result.stderr)
            self.assertNotIn(BUNDLE_ID, result.stderr)

    def test_ad_hoc_signed_simulator_is_rejected_despite_device_plist(self):
        with TemporaryDirectory() as directory:
            app = self.fixture(Path(directory), simulator=True)
            subprocess.run(["/usr/bin/codesign", "--force", "--sign", "-", app],
                           capture_output=True, check=True, timeout=30)
            result = self.run_verifier(app)
            self.assertEqual(result.returncode, 1, result.stderr)
            self.assertIn("not an arm64 iPhoneOS device build", result.stderr)


if __name__ == "__main__":
    unittest.main()
