package io.github.fate_grand_automata.scripts.ai.sheba.v2

import io.github.fate_grand_automata.scripts.ai.AiModel
import io.github.fate_grand_automata.scripts.ai.ModelFiles
import io.github.fate_grand_automata.scripts.ai.ModelFormat
import io.github.fate_grand_automata.scripts.ai.ModelParts
import io.github.fate_grand_automata.scripts.ai.PartyModel
import io.github.fate_grand_automata.scripts.ai.sheba.DeckSheba
import io.github.fate_grand_automata.scripts.contract.FriendSearch
import io.github.fate_grand_automata.scripts.contract.PartyAnswer
import io.github.fate_grand_automata.scripts.contract.PartyQuestion
import io.github.fate_grand_automata.scripts.enums.SupportClass
import io.github.fate_grand_automata.scripts.fgagent.AiFiles
import io.github.fate_grand_automata.scripts.fgagent.MysticCodeBook
import io.github.fate_grand_automata.scripts.fgagent.account.AccountFiles
import io.github.fate_grand_automata.scripts.fgagent.account.OwnedServant
import io.github.fate_grand_automata.scripts.fgagent.decks.DeckFiles
import io.github.fate_grand_automata.scripts.fgagent.decks.DeckQuest
import io.github.fate_grand_automata.scripts.fgagent.decks.StoryFriend
import io.github.fate_grand_automata.scripts.fgagent.party.PartyMember

/**
 * Sheba as a [ShebaNet], which picks the friend, the own servants and their Craft Essences at once.
 *
 * It can't rate a party that is there already: its score is as high for five servants by chance as for its own five. What it expects
 * of its own party is only a score too: battles that are always won can have .05, so it is not given as [PartyAnswer.win].
 *
 * It would pick somebody else for nearly every battle, and it takes the game minutes to change them. So a party that it has picked stays
 * until its battle is lost, or somebody is new or was raised. In CHALDEAS that won 1.3% less of the battles after 1 or 15 others (each
 * +-1%), and 0.6% less after 5.
 *
 * @param files for the waves of the story as the game has them
 * @param accounts only for what the game says about servants and Craft Essences. Whom somebody has is in the questions
 */
class ShebaV2(
    private val nets: ModelFiles,
    private val files: AiFiles,
    decks: DeckFiles,
    private val accounts: AccountFiles,
) : PartyModel {
    private val tables by lazy { tablesOf(nets) }
    internal val encoder by lazy {
        // The pictures have the names of the game: the number at Atlas Academy, and the ascension
        ShebaEncoder(tables) {
            accounts.catalog.craftEssences[it]?.picture?.removePrefix("f_")?.dropLast(1)?.toIntOrNull()
        }
    }

    /** This model needs enemies. Without any, a rule chooses the friend, for which [DeckSheba] doesn't open its net. */
    private val withoutEnemies = DeckSheba(nets, decks, accounts)

    /** Everybody who is worth looking for, at the highest level without grails */
    private val wishes by lazy { tables.all.filter { it.rarity == 5 }.map { StoryFriend(it.number, it.lvMax) } }

    /** It takes longer to open than to answer, and while looking for a friend it is asked again and again. */
    private val opened = lazy { openNet(nets) }
    private val net by opened

    override fun prepare() = check(nets)

    override fun close() {
        if (opened.isInitialized()) net.close()
    }

    /** @param levels of all servants of the account then */
    private class Chosen(val members: List<PartyMember>, val levels: Map<Int, Int>)

    private var last: Chosen? = null

    private fun levelsOf(question: PartyQuestion) = question.account.servants.associate { it.number to it.level }

    /** Whether the party of now is the last one that the model has picked, and nothing speaks against it since */
    private fun stays(question: PartyQuestion): Boolean {
        fun List<PartyMember>.cards() = map { Triple(it.servant, it.craftEssence, it.isFull) }
        val chosen = last ?: return false

        val isThere = question.current?.members?.cards() == chosen.members.cards()

        return question.mayChange && !question.wasLost && isThere && levelsOf(question) == chosen.levels
    }

    /** The tab of the friend whom the model would pick if everybody was in the list, and the same without that tab */
    override fun lookFor(question: PartyQuestion): FriendSearch {
        val battle = question.battle ?: return withoutEnemies.lookFor(question)
        val asked = if (stays(question)) question.copy(mayChange = false) else question

        val first = pick(asked, battle, wishes).friend
        val second = pick(asked, battle, wishes.filter { tabOf(it) != tabOf(first) }).friend

        return FriendSearch(
            listOf(SupportClass.All, tabOf(first), tabOf(second)),
            listOf("찾는 프렌드: ${nameOf(first.servant)}, 다른 클래스에서는 ${nameOf(second.servant)}"),
        )
    }

    /** While there may be more friends, somebody is only taken if the model picks them over all [wishes]. */
    override fun party(question: PartyQuestion): PartyAnswer? {
        val battle = question.battle ?: return withoutEnemies.party(question)
        val friends = question.friends.filter { encoder.knows(it.servant) }
        if (question.canLookOn && friends.isEmpty()) return null
        require(friends.isNotEmpty()) { "There is nobody to borrow whom the model knows" }
        val others = if (question.canLookOn) {
            wishes.filter { wish -> friends.none { it.servant == wish.servant } }
        } else {
            emptyList()
        }
        val kept = last?.members?.takeIf { stays(question) }
        val pick = pick(if (kept != null) question.copy(mayChange = false) else question, battle, friends + others)
        if (pick.friend in others) return null
        if (!question.mayChange) return PartyAnswer(pick.friend, notes = listOf(textOf(pick.friend)))
        if (kept != null) {
            return PartyAnswer(pick.friend, kept, notes = listOf(textOf(pick.friend), "파티: 그대로 둠. 앞에서 짠 파티이고, 진 적이 없음"))
        }
        require(pick.members.size >= OWN_FRONT) { "The account has too few servants for a party that it can pay for" }
        last = Chosen(pick.members, levelsOf(question))

        return PartyAnswer(
            pick.friend,
            pick.members,
            notes = listOf(
                textOf(pick.friend),
                "모델이 고른 마술예장: ${MysticCodeBook.NAMES[pick.mysticCode] ?: pick.mysticCode}. 앱은 이것을 따르지 않음",
                "파티: 이 전투에 맞춰 새로 짬. 모델 점수 ${"%.2f".format(pick.win)}" +
                    if (pick.isFriendInFront) "" else ". 모델은 프렌드를 후열에 두려 했지만 앞줄에 섬",
            ),
        )
    }

    /** @param isFriendInFront the contract has no other place for them. If not, the third of the [members] was in the front line */
    private class Pick(
        val friend: StoryFriend,
        val members: List<PartyMember>,
        val mysticCode: String,
        val win: Float,
        val isFriendInFront: Boolean,
    )

    private fun pick(question: PartyQuestion, battle: DeckQuest, friends: List<StoryFriend>): Pick {
        val choices = choices(question, friends)
        val picks = net.pick(encoder.encode(battleOf(battle), choices))
        val own = picks.servants.mapNotNull(choices.servants::getOrNull)
        val friendRow = picks.servants.single { it - choices.servants.size in friends.indices }

        return Pick(
            friends[friendRow - choices.servants.size],
            own.mapIndexed { i, servant ->
                val ce = choices.craftEssences.getOrNull(picks.craftEssences[i])

                PartyMember(servant.number, servant.level, ce?.number, ce?.isFull == true)
            }.withFullOnes(choices.craftEssences),
            choices.mysticCodes[picks.mysticCode],
            picks.win,
            isFriendInFront = picks.servants.indexOf(friendRow) <= OWN_FRONT,
        )
    }

    /**
     * The model knows the level of one copy only, and sometimes picks one without all limit breaks though there is a full one that
     * nobody wears. That one costs the same and is never worse. Which Craft Essence somebody wears stays as it was picked.
     */
    private fun List<PartyMember>.withFullOnes(ces: List<ShebaCe>): List<PartyMember> {
        val left = ces.filter { it.isFull }.groupingBy { it.number }.eachCount().toMutableMap()
        filter { it.isFull }.forEach { left.merge(it.craftEssence!!, -1, Int::plus) }

        return map { member ->
            val spare = left[member.craftEssence] ?: 0
            if (member.isFull || spare <= 0) return@map member
            left[member.craftEssence!!] = spare - 1

            member.copy(isFull = true)
        }
    }

    /** If the party can't be changed, there is nothing else to pick from, and it does not cost too much. */
    internal fun choices(question: PartyQuestion, friends: List<StoryFriend>): ShebaChoices {
        val account = question.account
        val servants = account.servants.filter { encoder.knows(it.number) }
        val ces = account.craftEssences.flatMap(ShebaCe::of).filter(encoder::knows)
        val codes = account.mysticCodes.filter(encoder::knowsMysticCode).ifEmpty { listOf(FIRST_MYSTIC_CODE) }
        val limit = account.partyLimit ?: ShebaEncoder.COST_SCALE
        if (question.mayChange) return ShebaChoices(servants, friends, ces, codes, limit)

        val party = question.current?.members.orEmpty()
        val there = servants.filter { servant -> party.any { it.servant == servant.number } }
        require(there.isNotEmpty()) { "Nobody of this party is known" }
        val worn = ces.filter { ce -> party.any { it.craftEssence == ce.number && it.isFull == ce.isFull } }

        return ShebaChoices(
            there,
            friends,
            worn,
            codes,
            maxOf(limit, there.sumOf(encoder::costOf) + worn.sumOf(encoder::costOf)),
        )
    }

    internal fun battleOf(quest: DeckQuest) =
        files.storyBattles.find { it.key == quest.key }?.let(ShebaBattle::of) ?: ShebaBattle.of(quest)

    private fun tabOf(friend: StoryFriend): SupportClass {
        val className = accounts.catalog.servants[friend.servant]?.className

        return CLASS_TABS.find { it.name.lowercase() == className } ?: SupportClass.Extra
    }

    private fun textOf(friend: StoryFriend) = "프렌드: ${nameOf(friend.servant)} Lv.${friend.level}"

    private fun nameOf(servant: Int) = accounts.catalog.servants[servant]?.name ?: "No.$servant"

    companion object Format : ModelFormat {
        const val MODEL = "ai/sheba_v2.onnx"
        const val TABLES = "ai/sheba_v2_tables.json"

        /** The third one in the front line is the friend. */
        private const val OWN_FRONT = 2

        /** Every account has it. */
        private const val FIRST_MYSTIC_CODE = "chaldea"
        private val CLASS_TABS = SupportClass.entries.filter { it in SupportClass.Saber..SupportClass.Berserker }

        override val kind get() = AiModel.Parties

        override fun open(model: ByteArray) = ShebaNet(model)

        /** With a tiny account, which has no Craft Essences */
        override fun check(files: ModelFiles) {
            val tables = tablesOf(files)
            val somebody = tables.all.take(3).map { it.number }
            val choices = ShebaChoices(
                somebody.map { OwnedServant(it) },
                friends = listOf(StoryFriend(somebody.first(), 1)),
                craftEssences = emptyList(),
                listOf(FIRST_MYSTIC_CODE),
                ShebaEncoder.COST_SCALE,
            )
            val battle = ShebaBattle(listOf(listOf(ShebaEnemy(classId = 1, hp = 1000, isBoss = false))))
            val picks = openNet(files).use { it.pick(ShebaEncoder(tables) { null }.encode(battle, choices)) }

            require(somebody.size in picks.servants) { "It has not picked the only friend" }
        }

        override fun slot(parts: ModelParts) = ShebaV2(parts.nets, parts.files, parts.decks, parts.accounts)

        private fun openNet(files: ModelFiles) = files.open(this, ::ShebaNet)

        private fun tablesOf(files: ModelFiles) =
            ShebaTables.parse(files.asset(TABLES).use { it.readBytes().decodeToString() })
    }
}
