package io.github.fate_grand_automata.data

import assertk.assertThat
import assertk.assertions.containsExactly
import assertk.assertions.isEqualTo
import assertk.assertions.isGreaterThan
import assertk.assertions.isNotNull
import assertk.assertions.isNull
import assertk.assertions.isTrue
import io.github.fate_grand_automata.scripts.fgagent.account.CardInfo
import io.github.fate_grand_automata.util.LaplacePictures
import java.io.File
import kotlin.test.Test

/** The Japanese server has more cards than the Korean one, and other words */
class JapanesePartsTest {
    private val assets = File("src/main/assets")
    private val files = GameFiles { File(assets, it).inputStream() }
    private val korean = GameParts(files)
    private val japanese = GameParts(files, isJapanese = true)

    @Test
    fun `all cards of Korea keep their names and places`() {
        val before = korean.catalog
        val after = japanese.catalog

        assertThat(
            after.craftEssences.keys.take(before.craftEssences.size),
        ).isEqualTo(before.craftEssences.keys.toList())
        fun facts(cards: Map<Int, CardInfo>, known: Set<Int>) =
            cards.filterKeys(known::contains).map { (number, card) ->
                listOf(number, card.name, card.rarity, card.picture)
            }
        assertThat(facts(after.servants, before.servants.keys)).isEqualTo(facts(before.servants, before.servants.keys))
        assertThat(facts(after.craftEssences, before.craftEssences.keys))
            .isEqualTo(facts(before.craftEssences, before.craftEssences.keys))
        assertThat(after.servants.size).isGreaterThan(before.servants.size)
        // Indra and U-Olga Marie
        for (number in listOf(442, 444)) {
            assertThat(before.servants[number]).isNull()
            assertThat(after.servants[number]).isNotNull()
            assertThat(japanese.growthCosts.ascension(number, 0)).isNotNull()
        }
    }

    /** The scan takes the number of a face for the place of the Craft Essence */
    @Test
    fun `every craft essence has its face`() {
        assertThat(
            japanese.craftEssenceFaces.places.toList(),
        ).isEqualTo((1..japanese.catalog.craftEssences.size).toList())
    }

    @Test
    fun `quests and battles have Japanese names`() {
        val first = "war_100.json"
        val before = korean.storyBattles(first)
        val after = japanese.storyBattles(first)

        assertThat(after.map { it.key }).isEqualTo(before.map { it.key })
        assertThat(after.map { it.waves }).isEqualTo(before.map { it.waves })
        assertThat(after.none { battle -> battle.name.any { it in '가'..'힣' } }).isTrue()
        assertThat(japanese.sideQuests.quests.none { quest -> quest.name.any { it in '가'..'힣' } }).isTrue()
        assertThat(japanese.sideQuests.quests.map { quest -> quest.battles.map { it.key } })
            .isEqualTo(korean.sideQuests.quests.map { quest -> quest.battles.map { it.key } })
    }

    @Test
    fun `pictures of this server come before the Korean ones`() {
        val folders = mapOf(
            "Kr/items" to listOf("bone.png", "lens.png"),
            "Jp/items" to listOf("lens.png", "pearl.png"),
            "Kr/banners" to listOf("100.png"),
            "Jp/banners" to listOf("100.png", "501.png"),
            "Kr/account" to listOf("next.png", "title.png"),
            "Jp/account" to listOf("title.png"),
        )
        fun files(name: String, server: String) =
            LaplacePictures.filesOf(name, server) { folders[it].orEmpty() }.map { (folder, file) -> "$folder/$file" }

        assertThat(files("items", "Kr")).containsExactly("Kr/items/bone.png", "Kr/items/lens.png")
        assertThat(files("items", "Jp")).containsExactly("Jp/items/lens.png", "Jp/items/pearl.png", "Kr/items/bone.png")
        assertThat(files("banners", "Jp")).containsExactly("Jp/banners/100.png", "Jp/banners/501.png")
        assertThat(files("account", "Jp")).containsExactly("Jp/account/title.png", "Kr/account/next.png")
    }
}
