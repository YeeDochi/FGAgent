package io.github.fate_grand_automata.ui.laplace

import assertk.assertThat
import assertk.assertions.isEqualTo
import io.github.fate_grand_automata.scripts.fgagent.account.Account
import io.github.fate_grand_automata.scripts.fgagent.account.AccountPart
import io.github.fate_grand_automata.scripts.fgagent.account.CardInfo
import io.github.fate_grand_automata.scripts.fgagent.account.Catalog
import io.github.fate_grand_automata.scripts.fgagent.account.OwnedCraftEssence
import io.github.fate_grand_automata.scripts.fgagent.account.OwnedItem
import io.github.fate_grand_automata.scripts.fgagent.account.OwnedMaterials
import io.github.fate_grand_automata.scripts.fgagent.account.OwnedServant
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.jsonArray
import kotlinx.serialization.json.jsonObject
import kotlin.test.Test

/** `app.js` reads these names. */
class AccountPageTest {
    private val page = AccountPage(
        Catalog(
            servants = mapOf(2 to CardInfo(2, "알트리아", 5, "saber", "f_1002")),
            craftEssences = mapOf(34 to CardInfo(34, "컬라이더스코프", 5, picture = "f_ce34")),
            materials = emptyList(),
            items = mapOf("bone" to "흉골"),
        ),
    )

    private fun shown(account: Account) = page.toJson(account)
    private fun json(text: String) = Json.parseToJsonElement(text)
    private fun JsonObject.first(list: String) = getValue(list).jsonArray[0].jsonObject

    @Test
    fun nothingWasReadYet() {
        val page = shown(Account())

        assertThat(page["exists"]).isEqualTo(json("false"))
        assertThat(page["updatable"]).isEqualTo(json("false"))
        assertThat(page["updated"]).isEqualTo(json("null"))
    }

    @Test
    fun aServantAndACraftEssence() {
        val other = OwnedServant(2, 50, 60, 1, listOf(4, 1, 1))
        val account = Account(
            servants = listOf(
                OwnedServant(
                    2, 80, 90, 2,
                    listOf(
                        10,
                        1,
                        1,
                    ),
                    listOf(3), listOf(0, 10, 0, 0, 0), 3, others = listOf(other),
                ),
            ),
            craftEssences = listOf(OwnedCraftEssence(34, copies = 2, limitBreaks = 4, level = 20, fullCopies = 1)),
            readAt = mapOf(AccountPart.Servants to 50L, AccountPart.CraftEssences to 70L),
        )
        val page = shown(account)

        assertThat(page["exists"]).isEqualTo(json("true"))
        assertThat(page["updated"]).isEqualTo(json("70"))
        assertThat(page.first("servants")).isEqualTo(
            json(
                """{"collection_no": 2, "name": "알트리아", "rarity": 5, "face": "f_1002.webp", "class": "saber", "level": 80,
                "max_level": 90, "np_level": 2, "skill_levels": [10, 1, 1], "locked_skills": [3], "append_skills": [0, 10, 0, 0, 0],
                "cards": 3, "others": [{"level": 50, "np_level": 1, "skill_levels": [4, 1, 1]}]}""",
            ),
        )
        assertThat(page.first("ces")).isEqualTo(
            json(
                """{"collection_no": 34, "name": "컬라이더스코프", "rarity": 5, "face": "f_ce34.webp", "copies": 2, "limit_breaks": 4,
                "level": 20, "mlb_copies": 1}""",
            ),
        )
    }

    @Test
    fun aServantThatIsNewerThanTheApp() {
        val servant = shown(Account(servants = listOf(OwnedServant(999)))).first("servants")

        assertThat(servant["name"]).isEqualTo(json("\"No.999\""))
        assertThat(servant["face"]).isEqualTo(json("null"))
    }

    @Test
    fun itemsAndMaterials() {
        val account =
            Account(
                items = listOf(OwnedItem("bone", 33), OwnedItem("", 1)),
                qp = 5,
                materials = OwnedMaterials(embers = mapOf("5*/ALL" to 87)),
            )
        val page = shown(account)

        assertThat(page["items"]).isEqualTo(
            json("""[{"key": "bone", "name": "흉골", "count": 33}, {"key": "", "name": "", "count": 1}]"""),
        )
        assertThat(page["resources"]).isEqualTo(json("""{"qp": 5}"""))
        assertThat(page.getValue("materials").jsonObject["embers"]).isEqualTo(json("""{"5*/ALL": 87}"""))
    }
}
