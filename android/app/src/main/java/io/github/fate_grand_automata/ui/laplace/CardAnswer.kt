package io.github.fate_grand_automata.ui.laplace

import io.github.fate_grand_automata.scripts.fgagent.account.Account
import io.github.fate_grand_automata.scripts.fgagent.account.AccountPart
import io.github.fate_grand_automata.scripts.fgagent.account.AccountValue
import io.github.fate_grand_automata.scripts.fgagent.account.CE_MAX_LEVELS
import io.github.fate_grand_automata.scripts.fgagent.account.CardInfo
import io.github.fate_grand_automata.scripts.fgagent.account.Catalog
import io.github.fate_grand_automata.scripts.fgagent.account.OwnedServant
import io.github.fate_grand_automata.scripts.fgagent.account.ServantDetails
import io.github.fate_grand_automata.scripts.fgagent.account.UnclearCard
import io.github.fate_grand_automata.scripts.fgagent.account.keeping
import io.github.fate_grand_automata.scripts.fgagent.account.with
import io.github.fate_grand_automata.scripts.fgagent.account.withSkills
import io.github.fate_grand_automata.scripts.fgagent.account.without
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.intOrNull

/** With the names that the pages have for the parts of the account */
internal val PARTS = mapOf("servants" to AccountPart.Servants, "ces" to AccountPart.CraftEssences)

internal fun Catalog.cards(part: AccountPart): Map<Int, CardInfo> =
    if (part == AccountPart.CraftEssences) craftEssences else servants

/**
 * What the user said on the pages about a card that the scan could not read for certain, or about a servant of the account.
 *
 * @param said `number` = which card it is, `null` = none that counts, and all its levels. The names are those of [AccountPage]
 * @param values what this build reads. The user isn't asked for the rest
 * @throws LaplaceException if a card can't be like this
 */
internal class CardAnswer(
    private val catalog: Catalog,
    private val said: JsonObject,
    private val values: Set<AccountValue> = AccountValue.ALL,
) {
    fun about(account: Account, card: UnclearCard): Account {
        val number = (said["number"] as? JsonPrimitive)?.intOrNull ?: return account.without(card)
        val info = catalog.cards(card.part)[number] ?: throw LaplaceException("모르는 카드입니다. 다시 골라 주세요")

        return if (card.part == AccountPart.Servants) {
            val before = account.servants.find { it.number == number }
            account.with(card, servant(number, card.cards).keeping(before, values))
        } else {
            val breaks = said.number("limit_breaks", "한계돌파", 0..4)
            val most = CE_MAX_LEVELS[info.rarity]?.get(breaks) ?: HIGHEST_LEVEL

            account.with(card, number, breaks, said.number("level", "레벨", 1..most))
        }
    }

    /**
     * What only the game knows stays as it was: how many cards there are, the other ones, and the command codes. The user has
     * seen all the rest, so the page doesn't ask any more for what the scan could not read of this servant.
     */
    fun correct(account: Account): Account {
        val before = account.servants.find { it.number == (said["number"] as? JsonPrimitive)?.intOrNull }
            ?: throw LaplaceException("지금 계정에 없는 서번트입니다. 화면을 다시 열어 주세요")
        val now = servant(before.number, before.cards).keeping(before, values)
            .copy(details = details(before.details), others = before.others)

        return account.copy(
            servants = account.servants.map { if (it.number == now.number) now else it },
            unclear = account.unclear.filterNot {
                it.part == AccountPart.Servants && it.isKnown && it.guess == now.number
            },
        )
    }

    private fun details(before: ServantDetails?): ServantDetails? {
        val hasFous = AccountValue.Fous in values
        val hasRankUps = AccountValue.RankUps in values
        val now = ServantDetails(
            fouHp = if (hasFous) said.number("fou_hp", "포우 HP", 0..ServantDetails.MOST_FOUS) else 0,
            fouAtk = if (hasFous) said.number("fou_atk", "포우 ATK", 0..ServantDetails.MOST_FOUS) else 0,
            skillUpgrades = numbers(AccountValue.RankUps, "skill_upgrades", "강화 퀘스트", 3, MOST_UPGRADES),
            npUpgrades = if (hasRankUps) said.number("np_upgrades", "보구 강화 퀘스트", 0..MOST_UPGRADES) else 0,
            codes = before?.codes.orEmpty(),
        )

        return when {
            before != null -> now.keeping(before, values)

            // Still nobody has opened them, and there is nothing to tell
            now == ServantDetails() -> null

            else -> now.keeping(null, values).run { copy(unread = unread + AccountValue.CommandCodes) }
        }
    }

    private fun servant(number: Int, cards: Int): OwnedServant {
        val most = said.number("max_level", "최대 레벨", 1..HIGHEST_LEVEL)

        return OwnedServant(
            number,
            level = said.number("level", "레벨", 1..most),
            maxLevel = most,
            np = if (AccountValue.NpLevels in values) said.number("np_level", "보구", 1..5) else 1,
            appends = numbers(AccountValue.AppendSkills, "append_skills", "어펜드 스킬", 5),
            cards = cards,
        ).withSkills(numbers(AccountValue.Skills, "skill_levels", "스킬", 3))
    }

    private fun numbers(value: AccountValue, name: String, label: String, count: Int, most: Int = HIGHEST_SKILL) =
        if (value in values) said.numbers(name, label, count, most) else List(count) { 0 }

    private fun JsonObject.number(name: String, label: String, range: IntRange) =
        (this[name] as? JsonPrimitive)?.intOrNull?.takeIf { it in range }
            ?: throw LaplaceException("$label 값은 ${range.first}부터 ${range.last}까지 적을 수 있습니다")

    /** 0 = not unlocked yet */
    private fun JsonObject.numbers(name: String, label: String, count: Int, most: Int) = (this[name] as? JsonArray)
        ?.mapNotNull { (it as? JsonPrimitive)?.intOrNull?.takeIf { level -> level in 0..most } }
        ?.takeIf { it.size == count }
        ?: throw LaplaceException("$label 값을 다시 확인해 주세요")

    private companion object {
        const val HIGHEST_LEVEL = 120
        const val HIGHEST_SKILL = 10

        /** The skill with the most versions in the data of Atlas Academy has five of them (2026-12). Nearly all have one or two. */
        const val MOST_UPGRADES = 4
    }
}
