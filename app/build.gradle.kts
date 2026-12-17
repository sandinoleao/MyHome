plugins {
    id("com.android.application")
    id("org.jetbrains.kotlin.android")
    id("org.jetbrains.kotlin.plugin.compose")
}

android {
    namespace = "br.myhome.app"
    compileSdk = 36

    defaultConfig {
        applicationId = "br.myhome.app"
        minSdk = 26
        targetSdk = 35
        // Versão vem do arquivo VERSION (a mesma do servidor); versionCode = maior*1000000 + menor*10000 + correção*100
        // (ex.: 1.1.0 -> 1010000), igual em builds locais e no GitHub Actions.
        versionName = (project.findProperty("versionName") as String?)
            ?: rootProject.file("VERSION").readText().trim()
        versionCode = versionName!!.split(".").map { it.toIntOrNull() ?: 0 }
            .let { (it.getOrElse(0) { 0 } * 1_000_000) + (it.getOrElse(1) { 0 } * 10_000) + (it.getOrElse(2) { 0 } * 100) }
    }

    // Chave fixa de release, fornecida por variáveis de ambiente (segredos do GitHub Actions).
    // Sem elas (build local), o APK release é assinado com a chave de debug.
    val keystorePath = System.getenv("ANDROID_KEYSTORE_PATH")
    signingConfigs {
        if (!keystorePath.isNullOrBlank()) {
            create("release") {
                storeFile = file(keystorePath)
                storePassword = System.getenv("ANDROID_KEYSTORE_PASSWORD")
                keyAlias = System.getenv("ANDROID_KEY_ALIAS")
                keyPassword = System.getenv("ANDROID_KEY_PASSWORD")
            }
        }
    }

    buildTypes {
        release {
            isMinifyEnabled = false
            signingConfig = signingConfigs.findByName("release") ?: signingConfigs.getByName("debug")
        }
    }

    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }
    kotlinOptions {
        jvmTarget = "17"
    }
    buildFeatures {
        compose = true
    }
    testOptions {
        unitTests.isIncludeAndroidResources = true
        // Espelho opcional do Maven Central para o Robolectric baixar o Android (ex.: rede com limite de acesso)
        unitTests.all { test ->
            System.getenv("ROBOLECTRIC_REPO_URL")?.let { test.systemProperty("robolectric.dependency.repo.url", it) }
            System.getenv("MYHOME_IT_URL")?.let { test.environment("MYHOME_IT_URL", it) }
        }
    }
}

dependencies {
    val composeBom = platform("androidx.compose:compose-bom:2024.10.01")
    implementation(composeBom)
    implementation("androidx.compose.ui:ui")
    implementation("androidx.compose.material3:material3")
    implementation("androidx.compose.material:material-icons-extended")
    implementation("androidx.activity:activity-compose:1.9.3")
    implementation("androidx.lifecycle:lifecycle-runtime-compose:2.8.7")
    implementation("androidx.core:core-ktx:1.13.1")
    implementation("org.jetbrains.kotlinx:kotlinx-coroutines-android:1.9.0")
    testImplementation("junit:junit:4.13.2")
    // org.json real nos testes JVM (o android.jar só traz stubs)
    testImplementation("org.json:json:20240303")
    // Telas renderizadas na JVM (Robolectric), para conferir o visual sem emulador
    testImplementation("org.robolectric:robolectric:4.14.1")
    testImplementation("androidx.test:core:1.6.1")
    testImplementation("androidx.compose.ui:ui-test-junit4")
    debugImplementation("androidx.compose.ui:ui-test-manifest")
}
