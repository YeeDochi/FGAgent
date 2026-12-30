package io.github.fate_grand_automata.util

import android.app.Application
import org.opencv.android.OpenCVLoader
import timber.log.Timber

open class AutomataApplication : Application() {
    override fun onCreate() {
        super.onCreate()

        initLogging()

        OpenCVLoader.initLocal()
    }

    private fun initLogging() {
        Timber.plant(FgaTree())
    }
}
