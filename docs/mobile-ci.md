# Native CI toolchains

Native source changes and manual dispatch run both client jobs. The iOS job uses the `xcode-27` hosted image on Apple silicon and checks Xcode 27.2 build `27B52`. It verifies the XcodeGen 2.48.0 archive, runs Swift checks for the upload queue and one-time pairing, and builds the unsigned arm64 iPhoneOS release target. Separate disposable Simulator runs exercise first-run enrollment and a new pairing attempt while an approved weight correction is queued. The iOS signing preflight has its own fixture tests using the macOS command-line tools. The simulator script selects an available iPhone and iOS runtime. [Native workflow](../.github/workflows/native-health.yml) · [GitHub-hosted runner labels](https://docs.github.com/en/actions/reference/runners/github-hosted-runners#standard-github-hosted-runners-for-public-repositories) · [Xcode image inventory](https://github.com/actions/runner-images/blob/main/images/macos/xcode-27-arm64-Readme.md)

The Android job uses `ubuntu-24.04` on x64, verifies the Eclipse Temurin `21.0.13.1+2` archive by SHA-256, and selects Android SDK `platforms;android-36.1` and `build-tools;36.1.0`. The checked-in wrapper verifies Gradle 9.9.2 before compiling both debug APKs, running the JVM tests, and building and linting unsigned release artifacts. Android command-line tools and the build's Bundletool inspect the packaged permissions, backup policies and notices. The job signs a copy of the audited APK with a one-day test key, checks the certificate fingerprint and compiled payload, and removes the test APK and key at exit. SDK package revisions and the hosted image may change within those labels. The workflow retains only read access for checkout, and both jobs disable checkout credential persistence. [Ubuntu runner inventory](https://github.com/actions/runner-images/blob/main/images/ubuntu/Ubuntu2404-Readme.md) · [Eclipse Temurin release](https://github.com/adoptium/temurin21-binaries/releases/tag/jdk-21.0.13.1%2B2) · [Gradle wrapper pin](../clients/android/gradle/wrapper/gradle-wrapper.properties) · [APK signature verification](https://developer.android.com/tools/apksigner)

To reproduce the generic iPhoneOS build, select Xcode 27.2 on a Mac with XcodeGen 2.48.0 and run from `clients/ios`.

```sh
xcodebuild -version
xcodegen generate --no-env
fitness_derived=$(mktemp -d -t fitness-log-native)
xcodebuild -project FitnessLogHealth.xcodeproj -scheme FitnessLogHealth -configuration Release \
  -destination 'generic/platform=iOS' -derivedDataPath "$fitness_derived" \
  CODE_SIGNING_ALLOWED=NO build
xcrun lipo -verify_arch arm64 "$fitness_derived/Build/Products/Release-iphoneos/FitnessLogHealth.app/FitnessLogHealth"
```

For Android, use the matching Temurin release for your host architecture, set `JAVA_HOME` and `ANDROID_HOME`, and install the SDK packages with `sdkmanager`. Run from `clients/android`.

```sh
java -version
sdkmanager --sdk_root="$ANDROID_HOME" 'platforms;android-36.1' 'build-tools;36.1.0' 'cmdline-tools;latest'
./gradlew --no-daemon :app:testDebugUnitTest :app:assembleDebug :app:assembleDebugAndroidTest
./gradlew --no-daemon :app:assembleRelease :app:bundleRelease :app:lintRelease :app:dumpReleaseBundleManifest
python3 tools/verify_release.py
```

Hosted execution is pending while the repository is local. Local build and test results, simulator instructions, and physical HealthKit and Health Connect checks are in the [native release verification guide](mobile-release-verification.md).
