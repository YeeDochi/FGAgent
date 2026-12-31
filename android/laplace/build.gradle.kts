import com.android.build.gradle.tasks.PackageApplication

plugins {
    alias(libs.plugins.android.application)
    alias(libs.plugins.hilt.android)
    alias(libs.plugins.ksp)
}

val laplaceVersion = providers.gradleProperty("laplace.version").get()
val laplaceVersionCode = laplaceVersion.split('.').map { it.toInt() }.let { (major, minor, patch) ->
    require(minor < 100 && patch < 100) { "laplace.version is $laplaceVersion" }
    major * 10_000 + minor * 100 + patch
}

// The app Laplace. It stands on FGA, whose app is the library :app, see docs/FGA_ON_TOP_PLAN.md
android {
    compileSdk {
        version = release(37) {
            minorApiLevel = 1
        }
    }

    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_11
        targetCompatibility = JavaVersion.VERSION_11
    }

    androidResources {
        generateLocaleConfig = true
    }

    defaultConfig {
        // It can never change again: for Android, another one is another app, without the accounts and settings of this one
        applicationId = "io.github.yeedochi.laplace"
        minSdk = 24
        targetSdk = 36
        // The same as in app/build.gradle.kts
        versionCode = laplaceVersionCode
        versionName = laplaceVersion
        manifestPlaceholders["cleartext"] = (findProperty("gameDataUrl") != null).toString()
    }

    signingConfigs {
        getByName("debug") {
            storeFile = file("../app/fgadebug.keystore")
            storePassword = "123abc"
            keyAlias = "fgadebug"
            keyPassword = "123abc"
        }
        create("release") {
            // Neither the file nor its password is in git, see docs/RELEASE.md
            storeFile = System.getenv("LAPLACE_KEYSTORE")?.let(::file)
            storePassword = System.getenv("LAPLACE_KEYSTORE_PASS")
            keyAlias = "laplace"
            keyPassword = System.getenv("LAPLACE_KEYSTORE_PASS")
        }
    }

    buildTypes {
        getByName("debug") {
            // Android runs whatever is debuggable without optimizing it, and reading a screen is all calculation.
            // -Plaplace.debuggable=true is for a debugger
            isDebuggable = providers.gradleProperty("laplace.debuggable").orNull == "true"
            signingConfig = signingConfigs.getByName("debug")
        }
        getByName("release") {
            isMinifyEnabled = true
            proguardFiles(
                getDefaultProguardFile("proguard-android-optimize.txt"),
                "../app/proguard-rules.pro",
                "proguard-rules.pro",
            )
            // Without the key it comes out unsigned, and no phone takes it
            signingConfig = signingConfigs.getByName("release").takeIf { it.storeFile != null }
            ndk {
                //noinspection ChromeOsAbiSupport
                abiFilters += providers.gradleProperty("laplace.abis").get().split(',')
            }
        }
        create("ci") {
            initWith(getByName("release"))
            // A release that can be tried without its key, beside the real one
            applicationIdSuffix = ".debug"
            signingConfig = signingConfigs.getByName("debug")
        }
    }
    lint {
        abortOnError = false
        disable += "MissingTranslation"
    }
    // run tests in CI builds instad of debug
    testBuildType = "ci"

    namespace = "io.github.fate_grand_automata.laplace"
}

androidComponents {
    // The one that is on the phones already. It keeps its accounts
    onVariants(selector().withBuildType("debug")) { it.applicationId = "io.github.fate_grand_automata.test" }
}

// The app knows nobody without the portraits of servants and craft essences
val checkPortraits = tasks.register("checkPortraits") {
    val portraits = listOf("faces/faces.bin", "faces/ces.bin", "faces/materials.bin", "account/pictures", "Kr/ces")
        .associateWith { file("../app/src/main/assets/$it") }
    doLast {
        val missing = portraits.filterValues { !it.exists() }.keys
        if (missing.isNotEmpty()) {
            throw GradleException(
                "No portraits: $missing. They are in git, and README.md says how to make them.",
            )
        }
    }
}

tasks.withType<PackageApplication>().configureEach { dependsOn(checkPortraits) }

dependencies {
    implementation(project(":app"))
    implementation(project(":libautomata"))
    implementation(project(":scripts"))
    implementation(project(":prefs"))

    implementation(libs.kotlin.stdlib)

    implementation(libs.dagger.hilt.android)
    ksp(libs.dagger.hilt.compiler)

    testImplementation(platform(libs.junit.bom)) {
        because("kotlin-test comes with conflicting junit versions")
    }
    testImplementation(libs.kotlin.test.junit5)
    testImplementation(libs.willowtreeapps.assertk)
}

tasks.withType<Test>().configureEach {
    useJUnitPlatform()

    // FgaNamesTest reads the texts and icons of both
    listOf("src", "../app/src").forEach { root ->
        inputs.files(fileTree(root) { include("*/res/**") }).withPathSensitivity(PathSensitivity.RELATIVE)
    }
}
