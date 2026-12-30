package io.github.fate_grand_automata.runner

import android.app.Service
import android.content.ContextWrapper
import android.content.Intent
import io.github.fate_grand_automata.di.script.ScriptComponentBuilder
import io.github.fate_grand_automata.ui.runner.ScriptRunnerUIState
import io.github.fate_grand_automata.ui.runner.ScriptRunnerUIStateHolder
import io.github.fate_grand_automata.util.ScriptState
import io.github.lib_automata.EntryPoint
import io.github.lib_automata.ExitManager
import io.github.lib_automata.ScreenshotService
import io.github.lib_automata.ScriptAbortException
import kotlinx.coroutines.CoroutineDispatcher
import kotlinx.coroutines.CoroutineExceptionHandler
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Runnable
import kotlinx.coroutines.SupervisorJob
import org.junit.jupiter.api.Assertions.assertTimeoutPreemptively
import java.lang.reflect.Proxy
import java.time.Duration
import kotlin.coroutines.CoroutineContext
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertFailsWith
import kotlin.test.assertIs
import kotlin.test.assertTrue

/** The start and the end of a run, without the windows in between. They need Android. */
class ScriptManagerTest {
    /** What the service has been given to do. Nothing of it happens before the test says so. */
    private val asked = ArrayDeque<Runnable>()
    private val problems = mutableListOf<Throwable>()
    private val screen = ScriptRunnerUIStateHolder()
    private val manager = made(
        object : Service() {
            override fun onBind(intent: Intent?) = null
        },
        ContextWrapper(null),
        screen,
        CoroutineScope(
            SupervisorJob() + CoroutineExceptionHandler { _, problem -> problems += problem } +
                object : CoroutineDispatcher() {
                    override fun dispatch(context: CoroutineContext, block: Runnable) {
                        asked += block
                    }
                },
        ),
    )

    private fun play() = manager.startScript(ContextWrapper(null), nothing(), nothing<ScriptComponentBuilder>())

    private val script = object : EntryPoint(ExitManager()) {
        override fun script() = error("Only its end is tried here")
    }

    /** Whatever the script does next, a look or a tap, asks this first. A paused script would wait there for ever. */
    private fun assertStopped() = assertTimeoutPreemptively(Duration.ofSeconds(5)) {
        assertFailsWith<ScriptAbortException> { script.exitManager.checkExitRequested() }
    }

    private fun running() {
        ScriptManager::class.java.getDeclaredField("scriptState").apply { isAccessible = true }
            .set(manager, ScriptState.Started(script, recording = null))
    }

    @Test
    fun `a second tap on Play prepares no second run`() {
        repeat(3) { play() }

        assertEquals(1, asked.size)
    }

    /** Here that is because the test has no settings for it. */
    @Test
    fun `Play works again after a run that could not be prepared`() {
        play()
        asked.removeFirst().run()
        assertEquals(1, problems.size)
        play()

        assertEquals(1, asked.size)
    }

    @Test
    fun `Play does nothing while a run goes on, or until it has ended`() {
        running()
        play()
        manager.stopScript()
        play()

        assertEquals(0, asked.size)
    }

    @Test
    fun `Stop ends the run before its next tap`() {
        running()
        script.exitManager.checkExitRequested()
        manager.stopScript()

        assertStopped()
        assertIs<ScriptState.Stopping>(manager.scriptState)
        assertEquals(false, screen.isPlayButtonEnabled)
    }

    /** That is where the Stop button is. */
    @Test
    fun `so does Stop during a pause`() {
        running()
        assertTrue(manager.pause(ScriptManager.PauseAction.Pause))
        assertIs<ScriptRunnerUIState.Paused>(screen.uiState)
        manager.stopScript()

        assertStopped()
        // It can't be woken up again
        assertEquals(false, manager.pause(ScriptManager.PauseAction.Resume))
    }

    private companion object {
        /** @param parts what the test looks at. All other parts of the app are empty, and fail if they are used. */
        fun made(vararg parts: Any): ScriptManager {
            val new = ScriptManager::class.java.constructors.single()

            return new.newInstance(
                *new.parameterTypes.map { type -> parts.find(type::isInstance) ?: empty(type) }.toTypedArray(),
            ) as ScriptManager
        }

        inline fun <reified T : Any> nothing() = empty(T::class.java) as T

        fun empty(type: Class<*>): Any = if (type.isInterface) {
            Proxy.newProxyInstance(type.classLoader, arrayOf(type)) { _, method, _ -> error("No ${method.name} here") }
        } else {
            // The constructors ask Android for a lot. The compiler doesn't know this class, as Android doesn't have it.
            val unsafe = Class.forName("sun.misc.Unsafe")
            val instance = unsafe.getDeclaredField("theUnsafe").apply { isAccessible = true }.get(null)
            unsafe.getMethod("allocateInstance", Class::class.java).invoke(instance, type)
        }
    }
}
