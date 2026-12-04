#!/bin/bash
set -euo pipefail
umask 077
export PYTHONDONTWRITEBYTECODE=1

pending_correction=0
case "${1:-}" in
    "") ;;
    --pending-correction) pending_correction=1 ;;
    --help|-h) echo "Usage: $0 [--pending-correction]"; exit 0 ;;
    *) echo "Usage: $0 [--pending-correction]" >&2; exit 2 ;;
esac
if [[ "$#" -gt 1 ]]; then
    echo "Usage: $0 [--pending-correction]" >&2
    exit 2
fi

client_dir=$(cd "$(dirname "$0")/../.." && pwd)
repo_dir=$(cd "$client_dir/../.." && pwd)
simulator_tests="$client_dir/Tests/Simulator"
verifier="$simulator_tests/verify_enrollment.py"
fitness_test_dir=$(mktemp -d "${TMPDIR:-/tmp}/fitness-log-ios-tests.XXXXXXXX")
fitness_simulator=
fitness_fixture_pid=

cleanup() {
    if [[ -n "$fitness_fixture_pid" ]]; then
        kill -TERM "$fitness_fixture_pid" 2>/dev/null || true
        wait "$fitness_fixture_pid" 2>/dev/null || true
    fi
    if [[ -n "$fitness_simulator" ]]; then
        xcrun simctl shutdown "$fitness_simulator" >/dev/null 2>&1 || true
        xcrun simctl delete "$fitness_simulator" >/dev/null 2>&1 || true
    fi
    rm -r -- "$fitness_test_dir"
}
simulator_outbox() {
    local container
    container=$(xcrun simctl get_app_container "$fitness_simulator" org.example.fitnesslog.health.simulator data)
    case "$container" in
        */CoreSimulator/Devices/"$fitness_simulator"/data/Containers/Data/Application/*)
            printf '%s\n' "$container/Library/Application Support/HealthOutbox" ;;
        *) echo "The data container does not belong to the test Simulator." >&2; return 1 ;;
    esac
}

trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM

# Generate outside the checkout so the shipping project stays independent of the test target.
cp "$client_dir/project.yml" "$client_dir/project-tests.yml" "$fitness_test_dir/"
cp -R "$client_dir/Sources" "$fitness_test_dir/"
mkdir -p "$fitness_test_dir/Tests/Simulator"
cp "$simulator_tests/FitnessLogSetupTests.swift" "$simulator_tests/PendingCorrectionPairingTests.swift" \
    "$fitness_test_dir/Tests/Simulator/"
cd "$fitness_test_dir"

# Choose a device supported by the newest installed iOS runtime satisfying the app deployment target.
selection=$(xcrun simctl list runtimes available -j | python3 -c '
import json, sys
candidates = []
for runtime in json.load(sys.stdin)["runtimes"]:
    version = tuple(int(part) for part in runtime["version"].split("."))
    if not runtime.get("isAvailable") or not runtime["identifier"].startswith("com.apple.CoreSimulator.SimRuntime.iOS-") or version < (17,):
        continue
    for device in runtime.get("supportedDeviceTypes", []):
        if device.get("productFamily") == "iPhone":
            candidates.append((version, runtime["identifier"], device["identifier"]))
            break
if not candidates:
    sys.exit("Install an iOS 17 or newer simulator runtime with support for an iPhone.")
_, runtime_id, device_id = max(candidates)
print(runtime_id, device_id)
')
read -r runtime_id device_id <<< "$selection"
fitness_simulator=$(xcrun simctl create "Fitness Log test $(basename "$fitness_test_dir")" "$device_id" "$runtime_id")
project_options=(-project FitnessLogHealth.xcodeproj -scheme FitnessLogHealth
    -derivedDataPath "$fitness_test_dir/DerivedData"
    CODE_SIGNING_ALLOWED=YES CODE_SIGN_IDENTITY=- CODE_SIGN_STYLE=Manual DEVELOPMENT_TEAM=)
test_options=(-destination "platform=iOS Simulator,id=$fitness_simulator" -parallel-testing-enabled NO
    -testLanguage en -testRegion US -test-timeouts-enabled YES -default-test-execution-time-allowance 240)
fixture_timezone=Pacific/Auckland

if [[ "$pending_correction" == 1 ]]; then
    fixture_timezone=UTC
    # The stock setup test resource is listed by XcodeGen. Leave it empty for this case and
    # supply the real pending-correction configuration to the XCTest process after building.
    echo '{}' > TestFixture.json
    xcodegen generate --spec project-tests.yml --no-env
    if ! xcodebuild "${project_options[@]}" -destination 'generic/platform=iOS Simulator' -jobs 1 \
        build-for-testing > xcode-build.log 2>&1; then
        cat xcode-build.log >&2
        exit 1
    fi
    xcrun --sdk macosx swiftc -j 1 -swift-version 5 -warnings-as-errors \
        Sources/HealthTotals.swift Sources/HealthOutbox.swift "$simulator_tests/SeedPendingCorrection.swift" \
        -o seed-pending-correction
    test_runs=("$fitness_test_dir/DerivedData/Build/Products/"*.xctestrun)
    if [[ "${#test_runs[@]}" != 1 || ! -f "${test_runs[0]}" ]]; then
        echo "Expected one generated XCTest run file." >&2
        exit 1
    fi
    chmod 600 "${test_runs[0]}"
fi

xcrun simctl bootstatus "$fitness_simulator" -b
if [[ "$pending_correction" == 1 ]]; then
    xcrun simctl install "$fitness_simulator" \
        "$fitness_test_dir/DerivedData/Build/Products/Debug-iphonesimulator/FitnessLogHealth.app"
fi

# Only the freshly created simulator trusts this CA. The app uses its normal TLS checks.
cat > root.cnf <<'CONFIG'
[req]
prompt = no
distinguished_name = root
x509_extensions = extensions
[root]
CN = Fitness Log simulator test root
[extensions]
basicConstraints = critical,CA:true,pathlen:0
keyUsage = critical,keyCertSign,cRLSign
subjectKeyIdentifier = hash
CONFIG
cat > leaf.cnf <<'CONFIG'
[leaf]
basicConstraints = critical,CA:false
keyUsage = critical,digitalSignature,keyEncipherment
extendedKeyUsage = serverAuth
subjectAltName = IP:127.0.0.1
authorityKeyIdentifier = keyid,issuer
CONFIG
openssl req -x509 -newkey rsa:2048 -nodes -days 1 -sha256 -config root.cnf \
    -keyout ca.key -out ca.pem 2> certificates.log
openssl req -new -newkey rsa:2048 -nodes -subj '/CN=Fitness Log loopback' \
    -keyout leaf.key -out leaf.csr 2>> certificates.log
openssl x509 -req -in leaf.csr -CA ca.pem -CAkey ca.key -CAcreateserial \
    -days 1 -sha256 -extfile leaf.cnf -extensions leaf -out leaf.pem 2>> certificates.log
openssl x509 -in ca.pem -outform DER -out ca.cer
xcrun simctl keychain "$fitness_simulator" add-root-cert "$fitness_test_dir/ca.cer"

python3 "$repo_dir/tools/ios-healthkit-fixture.py" --cert leaf.pem --key leaf.key \
    --connection-file "$fitness_test_dir/connection.json" --bind 127.0.0.1 --timezone "$fixture_timezone" > fixture.log 2>&1 &
fitness_fixture_pid=$!
for (( attempt = 0; attempt < 100; attempt++ )); do
    if [[ -f connection.json ]] || ! kill -0 "$fitness_fixture_pid" 2>/dev/null; then
        break
    fi
    sleep 0.1
done
if [[ ! -f connection.json ]]; then
    echo "The disposable HTTPS enrollment fixture did not start." >&2
    exit 1
fi

test_status=0
if [[ "$pending_correction" == 1 ]]; then
    # The Simulator is booted and the signed test bundle is ready before the invitation is issued.
    python3 "$simulator_tests/pending_correction.py" prepare --connection connection.json --ca ca.pem \
        --xctestrun "${test_runs[0]}" --outbox-seed seed.json --checkpoint checkpoint.json
    ./seed-pending-correction seed.json "$fitness_test_dir/staged-outbox"
    outbox=$(simulator_outbox)
    mkdir -p "$outbox"
    cp -p staged-outbox/*.json "$outbox/"
    xcodebuild -xctestrun "${test_runs[0]}" "${test_options[@]}" -jobs 1 \
        -only-testing:FitnessLogHealthUITests/PendingCorrectionPairingTests/testFreshInvitationCannotReplacePairingWhileAnApprovedCorrectionIsSaved \
        test-without-building > xcode-test.log 2>&1 || test_status=$?
else
    python3 "$verifier" --prepare TestFixture.json connection.json ca.pem
    xcodegen generate --spec project-tests.yml --no-env
    xcodebuild "${project_options[@]}" "${test_options[@]}" -jobs 2 \
        -only-testing:FitnessLogHealthUITests/FitnessLogSetupTests test > xcode-test.log 2>&1 || test_status=$?
fi
python3 "$verifier" --redact xcode-test.log connection.json ca.pem
if [[ "$test_status" != 0 ]]; then
    exit "$test_status"
fi
if [[ "$pending_correction" == 1 ]]; then
    if ! grep -Eq "Test Case .*testFreshInvitationCannotReplacePairingWhileAnApprovedCorrectionIsSaved.* passed" xcode-test.log; then
        echo "The pending-correction XCTest did not report a passing result." >&2
        exit 1
    fi
    outbox=$(simulator_outbox)
    python3 "$simulator_tests/pending_correction.py" verify --connection connection.json --ca ca.pem \
        --checkpoint checkpoint.json --staged-outbox staged-outbox --simulator-outbox "$outbox"
else
    python3 "$verifier" connection.json ca.pem
fi
