import java.io.ByteArrayOutputStream

plugins {
    id("com.android.application") version "9.2.0"
}

val physicalQa = when (providers.gradleProperty("fitnessLogQa").orNull) {
    null, "false" -> false
    "true" -> true
    else -> error("Use -PfitnessLogQa=true or omit the QA option.")
}
if (physicalQa) layout.buildDirectory.set(layout.projectDirectory.dir("build/qa"))

android {
    namespace = "org.fitnesslog.health"
    compileSdk {
        version = release(36) {
            minorApiLevel = 1
        }
    }
    buildToolsVersion = "36.1.0"

    defaultConfig {
        applicationId = if (physicalQa) "org.fitnesslog.health.qa" else "org.fitnesslog.health"
        manifestPlaceholders["fitnessLogLabel"] = if (physicalQa) "@string/app_name_qa" else "@string/app_name"
        minSdk = 28
        targetSdk = 36
        versionCode = 1
        versionName = "0.1.0"
        testInstrumentationRunner = "androidx.test.runner.AndroidJUnitRunner"
    }

    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }
}

dependencies {
    implementation("androidx.activity:activity:1.10.1")
    implementation("androidx.health.connect:connect-client:1.1.0")
    implementation("androidx.work:work-runtime-ktx:2.12.0")
    implementation("org.jetbrains.kotlinx:kotlinx-coroutines-android:1.10.2")
    testImplementation("junit:junit:4.13.2")
    testImplementation("org.json:json:20250107")
    testImplementation("androidx.health.connect:connect-testing:1.0.0-alpha03")
    androidTestImplementation("androidx.test:core:1.7.0")
    androidTestImplementation("androidx.test:runner:1.7.0")
    androidTestImplementation("androidx.test.ext:junit:1.3.0")
}

val releaseBundle = layout.buildDirectory.file("outputs/bundle/release/app-release.aab")
val releaseBundleManifest = layout.buildDirectory.file("reports/release-audit/bundle-manifest.xml")

tasks.register<JavaExec>("dumpReleaseBundleManifest") {
    dependsOn("bundleRelease")
    // Use the bundletool version already resolved by the pinned Android Gradle Plugin.
    classpath = buildscript.configurations.getByName("classpath")
    mainClass.set("com.android.tools.build.bundletool.BundleToolMain")
    args("dump", "manifest", "--bundle=${releaseBundle.get().asFile}")
    inputs.file(releaseBundle)
    outputs.file(releaseBundleManifest)
    val manifest = ByteArrayOutputStream()
    standardOutput = manifest
    doLast {
        val report = releaseBundleManifest.get().asFile
        report.parentFile.mkdirs()
        report.writeBytes(manifest.toByteArray())
    }
}
