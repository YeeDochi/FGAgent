package io.github.fate_grand_automata.laplace

import dagger.hilt.android.HiltAndroidApp
import io.github.fate_grand_automata.util.AutomataApplication
import io.github.fate_grand_automata.util.LogFile
import io.github.fate_grand_automata.util.RunLog
import java.io.File

@HiltAndroidApp
class LaplaceApplication : AutomataApplication() {
    override fun onCreate() {
        super.onCreate()

        getExternalFilesDir(null)?.let { RunLog.open(LogFile(File(it, "fgagent/log"))) }
    }
}
