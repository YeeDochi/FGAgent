package io.github.fate_grand_automata.scripts.fgagent

import io.github.fate_grand_automata.scripts.ai.ServantTables

/** What the user reads about each of the models */
data class ModelVersions(val laplace: String, val sheba: String, val trismegistus: String)

/** What a battle needs from outside of the screen. The party can be replaced without a new app. */
interface AiFiles {
    /** What is known about servants, skills and Craft Essences */
    val tables: ServantTables

    /** All battles of the main story. New chapters can be added without a new app. */
    val storyBattles: List<StoryBattle>

    /**
     * To recognize supports. New servants can be added without a new app.
     *
     * @throws BattleSetupException if the file can't be read
     */
    val faces: FaceBook

    /** To read which story quest is the next one */
    val questLetters: QuestLetters

    /** To recognize servants in a battle who look different there than on every card */
    val battleNames: BattleNames

    /** For the weekly missions: what they say, and which quests have the enemies that they ask for */
    val missions: MissionFiles

    /** For showing which models play */
    val modelVersions: ModelVersions

    /** @throws BattleSetupException if the chosen account is on another server than the game */
    fun checkAccount() = Unit

    /**
     * What somebody has written down about a party, e.g. which option of a skill to choose. Nobody has to: who fights is on
     * the screen.
     *
     * @return `null` if there is nothing
     * @throws BattleSetupException if it can't be read
     */
    fun setup(): BattleSetup?

    /** The party that was last seen on the party screen, `null` if none was. It is for battles that are already going on. */
    fun lastParty(): BattleSetup?

    fun remember(party: BattleSetup)
}
