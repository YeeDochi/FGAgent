import com.android.build.gradle.tasks.PackageApplication

plugins {
    alias(libs.plugins.android.application)
    alias(libs.plugins.hilt.android)
    alias(libs.plugins.ksp)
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
        // Still the one of FGA: with another one, the accounts and settings of the installed app would be gone
        applicationId = "io.github.fate_grand_automata"
        minSdk = 24
        targetSdk = 36
        // The same as in app/build.gradle.kts
        versionCode = System.getenv("FGA_VERSION_CODE")?.toInt() ?: 1
        versionName = System.getenv("FGA_VERSION_NAME") ?: System.getenv("FGA_VERSION_CODE") ?: "0.1.0"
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
            storeFile = file("../app/fgautomata.keystore")
            storePassword = System.getenv("KEYSTORE_PASS")
            keyAlias = "fgautomata"
            keyPassword = System.getenv("KEYSTORE_PASS")
        }
    }

    buildTypes {
        getByName("debug") {
            // Android runs whatever is debuggable without optimizing it, and reading a screen is all calculation.
            // -Plaplace.debuggable=true is for a debugger
            isDebuggable = providers.gradleProperty("laplace.debuggable").orNull == "true"
            applicationIdSuffix = ".test"
            signingConfig = signingConfigs.getByName("debug")
        }
        getByName("release") {
            isMinifyEnabled = true
            proguardFiles(
                getDefaultProguardFile("proguard-android-optimize.txt"),
                "../app/proguard-rules.pro",
                "proguard-rules.pro",
            )
            signingConfig = signingConfigs.getByName("release")
        }
        create("ci") {
            initWith(getByName("release"))
            applicationIdSuffix = ".debug"
            signingConfig = signingConfigs.getByName("debug")

            ndk {
                //noinspection ChromeOsAbiSupport
                abiFilters.add("armeabi-v7a")
                abiFilters.add("arm64-v8a")
            }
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
