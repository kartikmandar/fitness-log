"""Check Android release artifacts after the Gradle release tasks."""

import argparse
import hashlib
import os
import re
import subprocess
import xml.etree.ElementTree as ET
from pathlib import Path
from zipfile import BadZipFile, ZipFile


ROOT = Path(__file__).resolve().parents[1]
ANDROID = "{http://schemas.android.com/apk/res/android}"
PRODUCTION_PACKAGE = "org.fitnesslog.health"
QA_PACKAGE = "org.fitnesslog.health.qa"
HEALTH_PROVIDER = "com.google.android.apps.healthdata"
PRIVACY_ACTIVITY = "org.fitnesslog.health.PrivacyActivity"
PRIVACY_ALIAS = "org.fitnesslog.health.ViewPermissionUsageActivity"
RATIONALE_ACTION = "androidx.health.ACTION_SHOW_PERMISSIONS_RATIONALE"
PERMISSION_USAGE_ACTION = "android.intent.action.VIEW_PERMISSION_USAGE"
PERMISSION_USAGE_CATEGORY = "android.intent.category.HEALTH_PERMISSIONS"
PERMISSION_USAGE_GUARD = "android.permission.START_VIEW_PERMISSION_USAGE"
HEALTH_PREFIX = "android.permission.health."
HEALTH_PERMISSIONS = {HEALTH_PREFIX + "READ_" + name for name in (
    "STEPS", "SLEEP", "EXERCISE", "ACTIVE_CALORIES_BURNED", "TOTAL_CALORIES_BURNED", "WEIGHT", "DISTANCE",
    "FLOORS_CLIMBED", "HEART_RATE", "RESTING_HEART_RATE", "HEART_RATE_VARIABILITY", "BODY_FAT", "LEAN_BODY_MASS",
    "BODY_TEMPERATURE", "VO2_MAX", "OXYGEN_SATURATION", "RESPIRATORY_RATE", "BLOOD_PRESSURE",
    "HYDRATION", "NUTRITION", "BLOOD_GLUCOSE",
    "HEALTH_DATA_HISTORY", "HEALTH_DATA_IN_BACKGROUND",
)}
NOTICES = (
    "THIRD_PARTY_NOTICES.txt", "Fitness-Log-MIT.txt", "Apache-2.0.txt",
    "Protocol-Buffers-BSD-3-Clause.txt", "Checker-Framework-Qualifiers-MIT.txt",
)
BACKUP_RESOURCE = "xml/no_health_backup"
JAR_SIGNATURE = re.compile(r"META-INF/(?:[^/]+\.(?:SF|RSA|DSA|EC)|SIG-[^/]+)", re.I)
SIGNER_DIGEST = re.compile(r"(?m)^Signer #([1-9][0-9]*) certificate SHA-256 digest: ([0-9a-fA-F]{64})$")


def require(condition, message):
    if not condition:
        raise ValueError(message)


def check_health_connect_entry_points(manifest, app, artifact):
    name = ANDROID + "name"
    exported = ANDROID + "exported"
    enabled = ANDROID + "enabled"
    permission = ANDROID + "permission"
    require(manifest.find(f"queries/package[@{name}='{HEALTH_PROVIDER}']") is not None,
            f"{artifact}: missing official Health Connect provider package query")
    require(app.get(enabled, "true") == "true", f"{artifact}: Health Connect permission entry points are disabled")

    # Compiled components keep their Kotlin namespace when the QA application ID changes.
    rationale = app.find(f"activity[@{name}='{PRIVACY_ACTIVITY}']")
    require(rationale is not None and rationale.get(exported) == "true" and rationale.get(enabled, "true") == "true"
            and rationale.get(permission, app.get(permission)) is None,
            f"{artifact}: Android 13 and older need an exported Health Connect rationale activity")
    require(rationale.find(f"intent-filter/action[@{name}='{RATIONALE_ACTION}']") is not None,
            f"{artifact}: missing Android 13 Health Connect rationale action")

    alias = app.find(f"activity-alias[@{name}='{PRIVACY_ALIAS}']")
    require(alias is not None and alias.get(exported) == "true" and alias.get(enabled, "true") == "true"
            and alias.get(ANDROID + "targetActivity") == PRIVACY_ACTIVITY,
            f"{artifact}: Android 14 and newer need an exported Health Connect alias targeting the rationale activity")
    require(alias.get(permission) == PERMISSION_USAGE_GUARD,
            f"{artifact}: Android 14 Health Connect alias must require START_VIEW_PERMISSION_USAGE")
    require(any(
        entry.find(f"action[@{name}='{PERMISSION_USAGE_ACTION}']") is not None
        and entry.find(f"category[@{name}='{PERMISSION_USAGE_CATEGORY}']") is not None
        for entry in alias.findall("intent-filter")
    ), f"{artifact}: Android 14 Health Connect alias needs the permission usage action and category in one filter")


def check_manifest(xml, artifact, backup_reference, *, qa=False):
    manifest = ET.fromstring(xml)
    package = QA_PACKAGE if qa else PRODUCTION_PACKAGE
    require(manifest.get("package") == package, f"{artifact}: wrong package")
    require(manifest.get(ANDROID + "sharedUserId") is None, f"{artifact}: unexpected shared Android storage identity")
    declarations = [node for node in manifest if node.tag in ("uses-permission", "uses-permission-sdk-23")]
    names = {node.get(ANDROID + "name", "") for node in declarations}
    granted = {name for name in names if name.startswith(HEALTH_PREFIX)}
    require(granted == HEALTH_PERMISSIONS,
            f"{artifact}: missing health permissions {sorted(HEALTH_PERMISSIONS - granted)}; "
            f"unexpected {sorted(granted - HEALTH_PERMISSIONS)}")
    require("android.permission.INTERNET" in names, f"{artifact}: missing Internet permission")
    for node in declarations:
        if node.get(ANDROID + "name") in HEALTH_PERMISSIONS:
            require(node.tag == "uses-permission" and node.get(ANDROID + "maxSdkVersion") is None,
                    f"{artifact}: restricted health permission {node.get(ANDROID + 'name')}")
    app = manifest.find("application")
    require(app is not None, f"{artifact}: missing application")
    check_health_connect_entry_points(manifest, app, artifact)
    for flag in ("allowBackup", "fullBackupContent", "usesCleartextTraffic"):
        require(app.get(ANDROID + flag) == "false", f"{artifact}: {flag} must be false")
    require(app.get(ANDROID + "debuggable", "false") == "false", f"{artifact}: debuggable release")
    require(app.get(ANDROID + "networkSecurityConfig") is None, f"{artifact}: review new network security config")
    require(app.get(ANDROID + "dataExtractionRules") == backup_reference, f"{artifact}: incorrect backup resource")
    initialization = [provider.get(ANDROID + "authorities") for provider in app.findall("provider")
                      if provider.get(ANDROID + "name") == "androidx.startup.InitializationProvider"]
    require(initialization == [package + ".androidx-startup"], f"{artifact}: incorrect package-scoped initialization provider")


def check_launcher_label(badging, *, qa=False):
    expected = "Fitness Log Sync QA" if qa else "Fitness Log Sync"
    require(re.findall(r"(?m)^application-label:[ \t]*'([^']+)'$", badging) == [expected],
            "APK: unexpected application label")


def check_apk_backup_resources(apk, aapt2, apkanalyzer):
    resources = subprocess.check_output([aapt2, "dump", "resources", apk], text=True)
    backup = re.search(rf"(?m)^\s*resource (0x[0-9a-f]+) {BACKUP_RESOURCE}\s*\n"
                       r"\s*\(\) \(file\) (res/\S+)", resources)
    require(backup is not None, "APK: missing compiled no_health_backup XML")
    resource_id, path = backup.groups()
    xml = subprocess.check_output([apkanalyzer, "resources", "xml", "--file", "/" + path, apk], text=True)
    rules = ET.fromstring(xml)
    require(rules.tag == "data-extraction-rules", "APK: invalid backup resource XML")
    for mode in ("cloud-backup", "device-transfer"):
        require(rules.find(f"{mode}/exclude[@domain='sharedpref'][@path='.']") is not None,
                f"APK: {mode} must exclude preferences")
    return "@ref/" + resource_id


def check_archive(artifact, module, required_files):
    with ZipFile(artifact) as archive:
        names = archive.namelist()
        require(not any(JAR_SIGNATURE.fullmatch(name) for name in names), f"{artifact.name}: contains signing metadata")
        for path in required_files:
            require(names.count(path) == 1 and archive.getinfo(path).file_size > 0,
                    f"{artifact.name}: missing or duplicate {path}")
        for name in NOTICES:
            entry = module + "assets/licenses/" + name
            source = ROOT / "app/src/main/assets/licenses" / name
            require(names.count(entry) == 1 and archive.read(entry) == source.read_bytes(),
                    f"{artifact.name}: missing or altered attribution {name}")


def apk_entries(archive):
    members = archive.infolist()
    entries = {entry.filename: entry for entry in members}
    require(len(entries) == len(members), "APK: duplicate archive entries")
    return entries


def content_digest(archive, entry):
    digest = hashlib.sha256()
    with archive.open(entry) as stream:
        for block in iter(lambda: stream.read(128 * 1024), b""):
            digest.update(block)
    return digest.digest()


def check_signed_payload(unsigned_apk, signed_apk):
    with ZipFile(unsigned_apk) as unsigned, ZipFile(signed_apk) as signed:
        original = apk_entries(unsigned)
        final = apk_entries(signed)
        require(original.keys() <= final.keys(), "Signed APK: missing compiled APK entries")
        added = final.keys() - original.keys()
        require(all(name == "META-INF/MANIFEST.MF" or JAR_SIGNATURE.fullmatch(name) for name in added),
                "Signed APK: unexpected entries beyond JAR signature metadata")
        for name, entry in original.items():
            other = final[name]
            require(entry.file_size == other.file_size and entry.compress_type == other.compress_type
                    and content_digest(unsigned, entry) == content_digest(signed, other),
                    f"Signed APK: compiled entry changed: {name}")


def check_signed_apk(unsigned_apk, signed_apk, expected_cert, apksigner, zipalign):
    result = subprocess.run([apksigner, "verify", "--verbose", "--print-certs", "-Werr", signed_apk],
                            capture_output=True, text=True, check=False)
    require(result.returncode == 0, "Signed APK: Android signature verification failed")
    signers = [(number, digest.lower()) for number, digest in SIGNER_DIGEST.findall(result.stdout)]
    require(signers == [("1", expected_cert)],
            "Signed APK: expected exactly one signer with the supplied certificate SHA-256")
    alignment = subprocess.run([zipalign, "-c", "-P", "16", "4", signed_apk],
                               capture_output=True, check=False)
    require(alignment.returncode == 0, "Signed APK: failed Android ZIP alignment check")
    check_signed_payload(unsigned_apk, signed_apk)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sdk-root", type=Path, default=os.environ.get("ANDROID_HOME"),
                        help="Android SDK with Command-line Tools and Build Tools (default: ANDROID_HOME)")
    parser.add_argument("--signed-apk", type=Path, help="also inspect the signed copy of the audited release APK")
    parser.add_argument("--certificate-sha256", help="expected SHA-256 from the signing certificate's DER bytes")
    parser.add_argument("--qa", action="store_true", help="audit the separate -PfitnessLogQa=true release outputs")
    args = parser.parse_args()
    if not args.sdk_root:
        parser.error("set ANDROID_HOME or pass --sdk-root")
    if (args.signed_apk is None) != (args.certificate_sha256 is None):
        parser.error("--signed-apk and --certificate-sha256 must be used together")
    if args.certificate_sha256 is not None:
        args.certificate_sha256 = args.certificate_sha256.replace(":", "").lower()
        if not re.fullmatch(r"[0-9a-f]{64}", args.certificate_sha256):
            parser.error("--certificate-sha256 requires a 64-digit hexadecimal fingerprint")

    build_tools = args.sdk_root / "build-tools/36.1.0"
    cmdline = args.sdk_root / "cmdline-tools/latest/bin"
    apkanalyzer = cmdline / ("apkanalyzer.bat" if os.name == "nt" else "apkanalyzer")
    aapt2 = build_tools / ("aapt2.exe" if os.name == "nt" else "aapt2")
    apksigner = build_tools / ("apksigner.bat" if os.name == "nt" else "apksigner")
    zipalign = build_tools / ("zipalign.exe" if os.name == "nt" else "zipalign")
    build = ROOT / "app/build"
    if args.qa:
        build /= "qa"
    apk = build / "outputs/apk/release/app-release-unsigned.apk"
    aab = build / "outputs/bundle/release/app-release.aab"
    bundle_manifest = build / "reports/release-audit/bundle-manifest.xml"

    try:
        apk_manifest = subprocess.check_output([apkanalyzer, "manifest", "print", apk], text=True)
        check_manifest(apk_manifest, "APK", check_apk_backup_resources(apk, aapt2, apkanalyzer), qa=args.qa)
        check_manifest(bundle_manifest.read_bytes(), "AAB", "@" + BACKUP_RESOURCE, qa=args.qa)
        check_launcher_label(subprocess.check_output([aapt2, "dump", "badging", apk], text=True), qa=args.qa)
        check_archive(apk, "", ("AndroidManifest.xml", "resources.arsc", "classes.dex"))
        check_archive(aab, "base/", ("base/manifest/AndroidManifest.xml", "base/resources.pb",
                                     "base/res/xml/no_health_backup.xml", "base/dex/classes.dex"))
        signature = subprocess.run([apksigner, "verify", apk], capture_output=True, text=True, check=False)
        require(signature.returncode == 1 and "Missing META-INF/MANIFEST.MF" in signature.stderr,
                "APK: apksigner did not identify an unsigned APK")
        if args.signed_apk is not None:
            check_signed_apk(apk, args.signed_apk, args.certificate_sha256, apksigner, zipalign)
    except (OSError, ValueError, ET.ParseError, BadZipFile, subprocess.CalledProcessError) as error:
        parser.exit(1, f"Android release audit failed: {error}\n")
    print(f"Verified unsigned Android APK and AAB with {len(HEALTH_PERMISSIONS)} health permissions, provider entry points and bundled attribution.")
    if args.signed_apk is not None:
        print("Verified signed Android APK, certificate SHA-256, alignment and exact compiled payload.")


if __name__ == "__main__":
    main()
