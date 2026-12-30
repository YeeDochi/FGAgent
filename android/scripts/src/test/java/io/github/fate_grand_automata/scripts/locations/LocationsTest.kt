package io.github.fate_grand_automata.scripts.locations

import io.github.fate_grand_automata.scripts.enums.RefillResourceEnum
import io.github.fate_grand_automata.scripts.fgagent.locations
import io.github.lib_automata.Size
import kotlin.test.Test
import kotlin.test.assertFailsWith

class LocationsTest {
    @Test
    fun `nobody is told where Saint Quartz is in the list for AP`() {
        for (size in listOf(Size(1920, 1080), Size(2340, 1080))) {
            val places = locations(size)

            assertFailsWith<IllegalStateException> { places.locate(RefillResourceEnum.SQ) }
        }
    }
}
