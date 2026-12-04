#!/usr/bin/env python3
"""Preflight iPhoneOS signing and physical-device readiness without installing an app.

Profile checks inspect Apple's diagnostic plist, not the authoritative DER profile
used by iOS. See Apple TN3125 (provisioning profiles), TN3127 (code requirements),
and TN3161 (certificates).
"""

import argparse
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import plistlib
import re
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
from typing import NamedTuple
from uuid import UUID
from xml.parsers.expat import ExpatError


APP_ID = "application-identifier"
TEAM_ID = "com.apple.developer.team-identifier"
HEALTHKIT = "com.apple.developer.healthkit"
BACKGROUND = "com.apple.developer.healthkit.background-delivery"
DEBUGGABLE = "get-task-allow"
MAX_PLIST_SIZE = 8 * 1024 * 1024
BUNDLE_ID = re.compile(r"[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*")
SIGNING_IDENTITY = re.compile(rb'(?m)^\s*\d+\)\s+([A-Fa-f0-9]{40})\s+"')
RESERVED_BUNDLE_IDS = {"org.example.fitnesslog.health", "org.example.fitnesslog.health.simulator"}
ARCHIVE_NAME = "FitnessLogHealthQA.xcarchive"


class FixtureWriter(NamedTuple):
    target: str
    label: str
    marker: str | None
    bundle_id: str

    @property
    def archive_name(self):
        return f"{self.target}.xcarchive"


WRITERS = {
    "sleep-a": FixtureWriter("FitnessSleepWriterA", "Fitness QA Sleep A", "A", "org.example.fitnesslog.health.fixturewriter.a"),
    "sleep-b": FixtureWriter("FitnessSleepWriterB", "Fitness QA Sleep B", "B", "org.example.fitnesslog.health.fixturewriter.b"),
    "body-mass": FixtureWriter("FitnessBodyMassWriter", "Fitness QA Body Mass", None,
                               "org.example.fitnesslog.health.fixturewriter.bodymass"),
}


class VerificationError(Exception):
    """Displayable diagnostics that omit signing and device details."""


class PhoneReadiness(NamedTuple):
    paired: bool
    developer_mode: bool
    connected: bool


def load_plist(data, diagnostic):
    try:
        value = plistlib.loads(data)
    except (ExpatError, OverflowError, TypeError, ValueError):
        raise VerificationError(diagnostic) from None
    if not isinstance(value, dict):
        raise VerificationError(diagnostic)
    return value


def check_bundle_info(info, expected_bundle_id=None):
    if (info.get("DTPlatformName") != "iphoneos" or info.get("CFBundleSupportedPlatforms") != ["iPhoneOS"]
            or info.get("CFBundlePackageType") != "APPL"):
        raise VerificationError("The bundle does not describe an iPhoneOS device app.")
    bundle_id = info.get("CFBundleIdentifier")
    executable = info.get("CFBundleExecutable")
    if not isinstance(bundle_id, str) or not BUNDLE_ID.fullmatch(bundle_id):
        raise VerificationError("The bundle has an invalid app identifier.")
    if expected_bundle_id is not None and bundle_id != expected_bundle_id:
        raise VerificationError("The bundle ID differs from the requested bundle ID.")
    if (not isinstance(executable, str) or not executable or executable in {".", ".."}
            or "/" in executable or "\0" in executable):
        raise VerificationError("The bundle has an invalid executable name.")
    return bundle_id, executable


def check_writer_info(info, writer):
    if (info.get("CFBundleDisplayName") != writer.label
            or info.get("FitnessFixtureWriter") != writer.marker
            or (writer.marker is None and "FitnessFixtureWriter" in info)):
        raise VerificationError("The writer's display name or fixture role does not match the selected writer.")
    purpose = info.get("NSHealthUpdateUsageDescription")
    if (not isinstance(purpose, str) or not purpose.strip() or "NSHealthShareUsageDescription" in info
            or "CFBundleURLTypes" in info):
        raise VerificationError("The writer must declare a HealthKit write purpose without read access or URL registration.")


def check_fixture_bundle_id(bundle_id, writer=None, production_bundle_id=None):
    if bundle_id.casefold() in RESERVED_BUNDLE_IDS:
        raise VerificationError("Choose a dedicated fixture bundle ID distinct from the example app and simulator bundles.")
    if production_bundle_id is not None and bundle_id.casefold() == production_bundle_id.casefold():
        raise VerificationError("Choose a fixture bundle ID distinct from the installed production app.")
    if any(bundle_id.casefold() == other.bundle_id for other in WRITERS.values() if other != writer):
        raise VerificationError("Choose a fixture bundle ID distinct from the other fixture roles.")


def includes_string(values, term):
    return isinstance(values, list) and all(isinstance(value, str) and value for value in values) and term in values


def check_profile(profile, signed, bundle_id, signer, *, now=None, writer=None):
    if not includes_string(profile.get("Platform"), "iOS"):
        raise VerificationError("The embedded profile is not for iOS.")
    devices = profile.get("ProvisionedDevices")
    if (not isinstance(devices, list) or not devices
            or not all(isinstance(device, str) and device for device in devices)
            or profile.get("ProvisionsAllDevices", False) is not False):
        raise VerificationError("The embedded profile is not scoped to registered test devices.")

    expiration = profile.get("ExpirationDate")
    if not isinstance(expiration, datetime):
        raise VerificationError("The embedded profile has no valid expiry.")
    if expiration.tzinfo is None:
        expiration = expiration.replace(tzinfo=timezone.utc)
    if expiration <= (now or datetime.now(timezone.utc)):
        raise VerificationError("The embedded profile has expired.")

    allowed = profile.get("Entitlements")
    if not isinstance(allowed, dict):
        raise VerificationError("The embedded profile has no entitlement allowlist.")
    if writer is None:
        if signed.get(HEALTHKIT) is not True or signed.get(BACKGROUND) is not True:
            raise VerificationError("Both HealthKit entitlements must be present in the app signature.")
        if allowed.get(HEALTHKIT) is not True or allowed.get(BACKGROUND) is not True:
            raise VerificationError("The embedded profile must authorize both HealthKit entitlements.")
    else:
        if signed.get(HEALTHKIT) is not True or BACKGROUND in signed:
            raise VerificationError("The writer signature must include HealthKit without Background Delivery.")
        if allowed.get(HEALTHKIT) is not True:
            raise VerificationError("The embedded profile must authorize HealthKit for the writer.")

    signed_id = signed.get(APP_ID)
    prefix, _, suffix = signed_id.partition(".") if isinstance(signed_id, str) else ("", "", "")
    if (not prefix or suffix != bundle_id or signed_id != allowed.get(APP_ID)
            or not includes_string(profile.get("ApplicationIdentifierPrefix"), prefix)):
        raise VerificationError("The app and profile must share an explicit App ID for the bundle.")

    # Legacy App ID prefixes can differ from the signing team ID.
    team = signed.get(TEAM_ID)
    if (not isinstance(team, str) or not team or team != allowed.get(TEAM_ID)
            or not includes_string(profile.get("TeamIdentifier"), team)):
        raise VerificationError("The signed team does not match the embedded profile.")

    certificates = profile.get("DeveloperCertificates")
    if (not isinstance(certificates, list) or not certificates
            or not all(isinstance(certificate, bytes) and certificate for certificate in certificates)
            or not signer or signer not in certificates):
        raise VerificationError("The app signing certificate is not allowed by the embedded profile.")

    debug = signed.get(DEBUGGABLE, False)
    if type(debug) is not bool or allowed.get(DEBUGGABLE, False) is not debug:
        raise VerificationError("The signed debugger entitlement does not match the embedded profile.")
    return "development" if debug else "Ad Hoc"


def regular_file(path, diagnostic, maximum_size=None):
    try:
        if (path.is_symlink() or not path.is_file()
                or (maximum_size is not None and path.stat().st_size > maximum_size)):
            raise VerificationError(diagnostic)
    except OSError:
        raise VerificationError(diagnostic) from None


def read_file(path, diagnostic):
    regular_file(path, diagnostic, MAX_PLIST_SIZE)
    try:
        return path.read_bytes()
    except OSError:
        raise VerificationError(diagnostic) from None


def tool(*command, diagnostic, cwd=None, timeout=30, env=None):
    try:
        return subprocess.run(command, cwd=cwd, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                              stderr=subprocess.DEVNULL, check=True, timeout=timeout).stdout
    except (OSError, subprocess.SubprocessError):
        raise VerificationError(diagnostic) from None


def verify_signature(app):
    tool("/usr/bin/codesign", "--verify", "--deep", "--strict", "--test-requirement", "=anchor apple generic", app,
         diagnostic="The app failed strict verification with an Apple-issued signing identity.")


def signed_entitlements(app):
    diagnostic = "Could not read entitlements from the app signature."
    data = tool("/usr/bin/codesign", "--display", "--entitlements", "-", "--xml", app, diagnostic=diagnostic)
    return load_plist(data, diagnostic)


def signing_certificate(app):
    # codesign writes the public leaf certificate to codesign0 in the working directory.
    diagnostic = "Could not extract the app signing certificate."
    with TemporaryDirectory(prefix="fitness-ios-signing-") as directory:
        tool("/usr/bin/codesign", "--display", "--extract-certificates", app,
             diagnostic=diagnostic, cwd=directory)
        return read_file(Path(directory) / "codesign0", diagnostic)


def read_profile(path):
    diagnostic = "Could not decode the iOS provisioning profile."
    regular_file(path, "No readable iOS provisioning profile was found.", MAX_PLIST_SIZE)
    data = tool("/usr/bin/security", "cms", "-D", "-i", path, diagnostic=diagnostic)
    return load_plist(data, diagnostic)


def cached_profile_paths(home):
    for location in ("Library/Developer/Xcode/UserData/Provisioning Profiles",
                     "Library/MobileDevice/Provisioning Profiles"):
        yield from (home / location).glob("*.mobileprovision")


def cached_profiles(home):
    for path in cached_profile_paths(home):
        try:
            yield read_profile(path)
        except VerificationError:
            continue


def local_signing_identities():
    data = tool("/usr/bin/security", "find-identity", "-v", "-p", "codesigning",
                diagnostic="Could not inspect local code-signing identity availability.")
    return {match.lower() for match in SIGNING_IDENTITY.findall(data)}


def locally_signable_profiles(profiles, identities, bundle_id, *, now=None, writer=None):
    matching = False
    usable = []
    for profile in profiles:
        entitlements = profile.get("Entitlements")
        certificates = profile.get("DeveloperCertificates")
        if not isinstance(entitlements, dict) or not isinstance(certificates, list) or not certificates:
            continue
        # A writer requests HealthKit alone even if the cached profile also permits Background Delivery.
        expected = entitlements if writer is None else {key: value for key, value in entitlements.items() if key != BACKGROUND}
        try:
            check_profile(profile, expected, bundle_id, certificates[0], now=now, writer=writer)
        except VerificationError:
            continue
        matching = True
        if any(hashlib.sha1(cert, usedforsecurity=False).hexdigest().encode("ascii") in identities
               for cert in certificates):
            usable.append(profile)
    if not matching:
        capability = "both HealthKit entitlements" if writer is None else "the writer's HealthKit entitlement"
        raise VerificationError(f"No cached, unexpired, device-scoped profile matches the requested bundle and {capability}.")
    if not usable:
        raise VerificationError("No valid local signing identity matches a certificate allowed by a compatible profile.")
    return usable


def core_device_rows(data):
    diagnostic = "Could not read the Xcode CoreDevice inventory."
    try:
        rows = json.loads(data)["result"]["devices"]
    except (KeyError, TypeError, ValueError):
        raise VerificationError(diagnostic) from None
    if not isinstance(rows, list) or not all(isinstance(row, dict) for row in rows):
        raise VerificationError(diagnostic)
    return rows


def local_core_devices():
    diagnostic = "Could not read the Xcode CoreDevice inventory."
    with TemporaryDirectory(prefix="fitness-ios-device-readiness-") as directory:
        inventory = Path(directory) / "devices.json"
        tool("/usr/bin/xcrun", "devicectl", "list", "devices", "--quiet", "--timeout", "10",
             "--json-output", inventory, diagnostic=diagnostic)
        return core_device_rows(read_file(inventory, diagnostic))


def physical_phone_readiness(row, registered):
    # Xcode 27 JSON v5 supplies the same facts in new groups. Do not mix the two schemas in a row.
    current = "properties" in row
    if current:
        properties = row["properties"]
        if not isinstance(properties, dict):
            return None
        hardware, device, connection = (properties.get(key) for key in ("hardware", "state", "connection"))
    else:
        hardware, device, connection = (row.get(key) for key in ("hardwareProperties", "deviceProperties", "connectionProperties"))
    if not isinstance(hardware, dict):
        return None
    identifier = hardware.get("udid")
    if (hardware.get("deviceType") != "iPhone" or hardware.get("reality") != "physical"
            or not isinstance(identifier, str) or identifier.casefold() not in registered):
        return None
    connection = connection if isinstance(connection, dict) else {}
    developer = device.get("developerModeStatus") if isinstance(device, dict) else None
    if current:
        developer_enabled = (isinstance(developer, dict) and set(developer) == {"enabled"}
                             and isinstance(developer["enabled"], dict))
    else:
        developer_enabled = developer == "enabled"
    return PhoneReadiness(paired=connection.get("pairingState") == "paired",
                          developer_mode=developer_enabled,
                          connected=connection.get("state" if current else "tunnelState") == "connected")


def verify_provisioned_phone(profiles, rows):
    registered = {identifier.casefold() for profile in profiles for identifier in profile["ProvisionedDevices"]}
    candidates = [readiness for row in rows if (readiness := physical_phone_readiness(row, registered)) is not None]
    if not candidates:
        raise VerificationError("No physical iPhone listed in the compatible provisioning profile was visible to Xcode.")
    paired = [phone for phone in candidates if phone.paired]
    if not paired:
        raise VerificationError("Xcode did not report a paired physical iPhone listed in the compatible profile.")
    developer_phones = [phone for phone in paired if phone.developer_mode]
    if not developer_phones:
        raise VerificationError("Xcode did not report Developer Mode enabled on a paired iPhone listed in the compatible profile.")
    if not any(phone.connected for phone in developer_phones):
        raise VerificationError("No provisioned, paired iPhone with Developer Mode enabled had a connected development tunnel.")


def require_macos():
    if sys.platform != "darwin":
        raise VerificationError("Run this check on macOS with the Apple command-line tools.")


def verify_local_readiness(bundle_id, *, writer=None):
    require_macos()
    if writer is not None:
        check_fixture_bundle_id(bundle_id, writer)
    profiles = locally_signable_profiles(cached_profiles(Path.home()), local_signing_identities(), bundle_id, writer=writer)
    verify_provisioned_phone(profiles, local_core_devices())


def verify_bundle(app, expected_bundle_id=None, *, check_device=False, writer=None):
    require_macos()
    if app.suffix != ".app" or not app.is_dir():
        raise VerificationError("Supply the path to an iPhoneOS .app bundle.")
    app = app.resolve()
    info_error = "Could not read the bundle Info.plist."
    info = load_plist(read_file(app / "Info.plist", info_error), info_error)
    bundle_id, filename = check_bundle_info(info, expected_bundle_id)
    if writer is not None:
        check_fixture_bundle_id(bundle_id, writer)
        check_writer_info(info, writer)
    executable = app / filename
    executable_error = "The app executable is not an arm64 iPhoneOS device build."
    regular_file(executable, executable_error)
    architectures = tool("/usr/bin/xcrun", "lipo", "-archs", executable, diagnostic=executable_error).split()
    platform = tool("/usr/bin/xcrun", "vtool", "-show-build", executable, diagnostic=executable_error)
    if architectures != [b"arm64"] or re.findall(rb"(?m)^\s*platform\s+(\S+)\s*$", platform) != [b"IOS"]:
        raise VerificationError(executable_error)

    verify_signature(app)
    signed = signed_entitlements(app)

    profile = read_profile(app / "embedded.mobileprovision")
    kind = check_profile(profile, signed, bundle_id, signing_certificate(app), writer=writer)
    if check_device:
        verify_provisioned_phone([profile], local_core_devices())
    return kind


def archive_profile(profile_path, bundle_id, *, writer=None):
    profile = read_profile(profile_path)
    data = read_file(profile_path, "Could not read the selected development profile.")
    locally_signable_profiles([profile], local_signing_identities(), bundle_id, writer=writer)
    entitlements = profile["Entitlements"]
    if entitlements.get(DEBUGGABLE) is not True:
        raise VerificationError("The fixture archive requires a device-scoped development profile.")
    team = entitlements.get(TEAM_ID)
    profile_id = profile.get("UUID")
    try:
        canonical_id = str(UUID(profile_id))
    except (AttributeError, TypeError, ValueError):
        raise VerificationError("The selected development profile has no valid UUID.") from None
    if not re.fullmatch(r"[A-Z0-9]{10}", team) or profile_id.lower() != canonical_id:
        raise VerificationError("The selected development profile has invalid signing metadata.")
    for cached in cached_profile_paths(Path.home()):
        try:
            if read_file(cached, "Could not read an installed profile.") == data:
                return data, team, profile_id
        except VerificationError:
            continue
    raise VerificationError("The exact selected development profile is absent from the local Xcode provisioning cache.")


def generate_fixture_project(source, workspace):
    shutil.copy2(source / "project.yml", workspace)
    shutil.copytree(source / "Sources", workspace / "Sources", symlinks=True)
    tool("xcodegen", "generate", "--no-env", cwd=workspace,
         diagnostic="Could not generate the isolated fixture project with XcodeGen.")
    info_path = workspace / "Info.plist"
    diagnostic = "Could not prepare fixture app metadata."
    info = load_plist(read_file(info_path, diagnostic), diagnostic)
    # Keep launch labels and external Settings links separate from the installed personal app.
    info["CFBundleDisplayName"] = "Fitness Log QA"
    info.pop("CFBundleURLTypes", None)
    info_path.write_bytes(plistlib.dumps(info))


def generate_writer_project(source, workspace):
    shutil.copy2(source / "project.yml", workspace)
    for folder in ("Sources", "BodyMassSources"):
        shutil.copytree(source / folder, workspace / folder, symlinks=True)
    tool("xcodegen", "generate", "--no-env", cwd=workspace,
         diagnostic="Could not generate the isolated writer project with XcodeGen.")


def archive_fixture(output_directory, bundle_id, profile_path, *, production_bundle_id=None, writer=None):
    require_macos()
    if output_directory.exists() or output_directory.is_symlink():
        raise VerificationError("Choose a new archive output directory.")
    if writer is not None and production_bundle_id is None:
        raise VerificationError("Provide the installed production bundle ID to archive a fixture writer.")
    check_fixture_bundle_id(bundle_id, writer, production_bundle_id)
    profile_data, team, profile_id = archive_profile(profile_path, bundle_id, writer=writer)
    source = Path(__file__).resolve().parents[1] / "clients" / "ios"
    parent = output_directory.parent.resolve(strict=True)
    build_environment = dict(os.environ)
    build_environment.pop("XCODE_XCCONFIG_FILE", None)
    with TemporaryDirectory(prefix=".fitness-ios-fixture-", dir=parent) as temporary:
        workspace = Path(temporary)
        if writer is None:
            generate_fixture_project(source, workspace)
            project, target, archive_name = "FitnessLogHealth.xcodeproj", "FitnessLogHealth", ARCHIVE_NAME
        else:
            generate_writer_project(source / "Tests" / "HealthFixtureWriter", workspace)
            project, target, archive_name = "FitnessLogSleepFixtureWriters.xcodeproj", writer.target, writer.archive_name
        archive = workspace / archive_name
        tool("/usr/bin/xcrun", "xcodebuild", "-project", project, "-scheme", target,
             "-configuration", "Release", "-destination", "generic/platform=iOS", "-jobs", "2",
             "-derivedDataPath", workspace / "DerivedData", "-archivePath", archive,
             "CODE_SIGN_STYLE=Manual", "CODE_SIGN_IDENTITY=Apple Development", "CODE_SIGNING_ALLOWED=YES",
             "CODE_SIGNING_REQUIRED=YES", f"DEVELOPMENT_TEAM={team}", f"PROVISIONING_PROFILE_SPECIFIER={profile_id}",
             f"PRODUCT_BUNDLE_IDENTIFIER={bundle_id}", "archive", cwd=workspace, timeout=900, env=build_environment,
             diagnostic="Xcode could not archive with the selected local development profile. Check signing inputs in Xcode.")
        app = archive / "Products" / "Applications" / f"{target}.app"
        profile_error = "The archived app does not contain the exact selected development profile."
        if read_file(app / "embedded.mobileprovision", profile_error) != profile_data:
            raise VerificationError(profile_error)
        if verify_bundle(app, bundle_id, writer=writer) != "development":
            raise VerificationError("The archived app did not use development signing.")
        if writer is None:
            metadata_error = "The archived app must use the Fitness Log QA label without a shared URL registration."
            info = load_plist(read_file(app / "Info.plist", metadata_error), metadata_error)
            if info.get("CFBundleDisplayName") != "Fitness Log QA" or "CFBundleURLTypes" in info:
                raise VerificationError(metadata_error)
        output = parent / output_directory.name
        output.mkdir(mode=0o700, exist_ok=False)
        try:
            archive.rename(output / archive_name)
        except OSError:
            # Remove only our empty reservation if publication did not finish.
            try:
                output.rmdir()
            except OSError:
                pass
            raise


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    parser.add_argument("app", type=Path, nargs="?", help="Path to an already signed development or Ad Hoc .app bundle.")
    parser.add_argument("--bundle-id", help="Require this bundle ID without printing it.")
    parser.add_argument("--writer", choices=WRITERS, help="Use the selected HealthKit fixture writer instead of the companion.")
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--local-readiness", action="store_true", help="Check cached signing assets and Xcode discovery before building.")
    modes.add_argument("--check-device", action="store_true", help="Check the signed app's profile against Xcode discovery.")
    modes.add_argument("--archive-directory", type=Path, help="Build a verified fixture archive in a new private directory.")
    parser.add_argument("--profile", type=Path, help="Existing cached development profile for --archive-directory.")
    parser.add_argument("--production-bundle-id", help="Protect the installed production app when making a fixture archive.")
    args = parser.parse_args(argv)
    writer = WRITERS.get(args.writer)
    if writer is not None:
        if not args.bundle_id or not BUNDLE_ID.fullmatch(args.bundle_id):
            parser.error("--writer requires a valid --bundle-id for the dedicated fixture.")
        if args.archive_directory is not None and args.production_bundle_id is None:
            parser.error("Archiving a fixture writer requires --production-bundle-id.")
    if args.production_bundle_id is not None:
        if args.archive_directory is None:
            parser.error("--production-bundle-id requires --archive-directory.")
        if not BUNDLE_ID.fullmatch(args.production_bundle_id):
            parser.error("--production-bundle-id must be a valid bundle identifier.")
    if args.archive_directory is not None:
        if args.app is not None or not args.bundle_id or not BUNDLE_ID.fullmatch(args.bundle_id) or args.profile is None:
            parser.error("--archive-directory requires --bundle-id and --profile without an app path.")
    elif args.profile is not None:
        parser.error("--profile requires --archive-directory.")
    elif args.local_readiness:
        if args.app is not None or not args.bundle_id or not BUNDLE_ID.fullmatch(args.bundle_id):
            parser.error("--local-readiness requires a valid --bundle-id without an app path.")
    elif args.app is None:
        parser.error("Supply a signed app path or use --local-readiness with --bundle-id.")
    elif args.check_device and (not args.bundle_id or not BUNDLE_ID.fullmatch(args.bundle_id)):
        parser.error("--check-device requires a valid --bundle-id for the dedicated test build.")
    try:
        if args.archive_directory is not None:
            archive_fixture(args.archive_directory, args.bundle_id, args.profile,
                            production_bundle_id=args.production_bundle_id, writer=writer)
        elif args.local_readiness:
            verify_local_readiness(args.bundle_id, writer=writer)
        else:
            kind = verify_bundle(args.app, args.bundle_id, check_device=args.check_device, writer=writer)
    except VerificationError as error:
        print(f"iPhoneOS HealthKit preflight failed. {error}", file=sys.stderr)
        return 1
    except (OSError, RuntimeError, ValueError):
        print("iPhoneOS HealthKit preflight failed. Could not inspect signing or readiness.", file=sys.stderr)
        return 1
    if args.archive_directory is not None:
        print("Verified development archive created. Select the dedicated iPhone separately before installing.")
    elif args.local_readiness:
        print("Local HealthKit readiness passed. A compatible cached profile, signing identity, and connected provisioned iPhone were found.")
    elif args.check_device:
        print(f"iPhoneOS HealthKit artifact and connected provisioned iPhone preflight passed ({kind}).")
    else:
        print(f"iPhoneOS HealthKit artifact preflight passed ({kind}). Installation and HealthKit behavior require a device test.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
