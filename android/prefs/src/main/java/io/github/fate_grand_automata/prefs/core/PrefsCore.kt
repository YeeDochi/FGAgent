package io.github.fate_grand_automata.prefs.core

import android.content.Context
import com.fredporciuncula.flow.preferences.Serializer
import dagger.hilt.android.qualifiers.ApplicationContext
import io.github.fate_grand_automata.scripts.ai.AiModel
import io.github.fate_grand_automata.scripts.enums.GameServer
import io.github.fate_grand_automata.scripts.enums.GameServers
import io.github.fate_grand_automata.scripts.enums.RefillResourceEnum
import io.github.fate_grand_automata.scripts.enums.ScriptModeEnum
import io.github.fate_grand_automata.scripts.fgagent.account.DailyQuest
import io.github.fate_grand_automata.scripts.prefs.PartyPick
import io.github.lib_automata.Location
import javax.inject.Inject
import javax.inject.Singleton

@Singleton
class PrefsCore @Inject constructor(
    maker: PrefMaker,
    accounts: AccountBook,
    @param:ApplicationContext val context: Context,
) {
    companion object {
        const val GAME_SERVER_AUTO_DETECT = "auto_detect"

        // increase for each changed Onboarding screen
        const val CURRENT_ONBOARDING_VERSION = 2

        private const val NO_PARTY_PICK = -100

        /** Never the key of a model of the app */
        const val OWN_MODEL = "own"
    }

    val onboardingCompletedVersion = maker.int("onboarding_completed_version")

    val scriptMode = maker.enum("script_mode", ScriptModeEnum.Battle)

    val gameServerRaw = maker.string(
        "game_server",
        GAME_SERVER_AUTO_DETECT,
    )

    val battleConfigList = maker.stringSet("autoskill_list")

    val storySkip = maker.bool("story_skip")
    val withdrawEnabled = maker.bool("withdraw_enabled")

    val stopOnCEGet = maker.bool("stop_on_ce_get")
    val stopOnFirstClearRewards = maker.bool("stop_on_first_clear_rewards")

    val useRootForScreenshots = maker.bool("use_root_screenshot")
    val useShizuku = maker.bool("use_shizuku")
    val recordScreen = maker.bool("record_screen")
    val screenshotDrops = maker.bool("screenshot_drops")
    val screenshotDropsUnmodified = maker.bool("screenshot_drops_unmodified")
    val screenshotBond = maker.bool("screenshot_bond")
    val hidePlayButton = maker.bool("hide_play_button")
    val debugMode = maker.bool("debug_mode")
    val autoStartService = maker.bool("auto_start_service")
    val checkForUpdates = maker.bool("check_for_updates", true)

    val shouldLimitFP = maker.bool("should_fp_limit")
    val limitFP = maker.int("fp_limit", 1)
    val receiveEmbersWhenGiftBoxFull = maker.bool("receive_embers_when_gift_box_full")

    val supportSwipesPerUpdate = maker.int("support_swipes_per_update_x", 10)
    val supportMaxUpdates = maker.int("support_max_updates_x", 20)

    val minSimilarity = maker.int("min_similarity", 80)
    val mlbSimilarity = maker.int("mlb_similarity", 70)
    val stageCounterSimilarity = maker.int("stage_counter_similarity", 85)
    val npCardTypeSimilarity = maker.int("card_type_similarity", 50)
    val npCardDetectionSimilarity = maker.int("np_card_detection_similarity", 80)
    val stageCounterNew = maker.bool("stage_counter_new")

    val skillDelay = maker.int("skill_delay", 500)
    val waitMultiplier = maker.int("wait_multiplier", 100)
    val waitBeforeTurn = maker.int("wait_before_turn", 500)
    val waitBeforeCards = maker.int("wait_before_cards", 2000)
    val waitAfterOrderChange = maker.int("wait_after_order_change", 1000)
    val servantDetailsWait = maker.int("servant_details_wait", 250)

    /** Our own: the party of the game that recommended parties go into, 1 to 15. Every account has its own, see [AccountBook] */
    val recommendedParty = accounts.int("recommended_party", 15)

    /** Which party goes into battle, by the kind of the run, see [PartyPick]. The parties of every account are its own. */
    val parties = AccountBook.PARTY_MODES.associateWith { accounts.int(AccountBook.partyKey(it), NO_PARTY_PICK) }

    /** What went for all of them before. It still does where nothing was picked. */
    val storyParties = maker.bool("story_parties", true)
    val storyMysticCodes = maker.bool("story_mystic_codes", true)

    /** How often to try a lost battle of the story again */
    val storyMaxDefeats = maker.int("story_max_defeats", 5)

    /** What may be used for that. Every account has its own. */
    val storyRaises = accounts.bool("story_raises")
    val storyMaterials = accounts.bool("story_materials")
    val storySummons = accounts.bool("story_summons")
    val storyQuartzSummons = accounts.bool("story_quartz_summons")

    /** How many Spirit Vein Stones may be used in a run to go on with lost battles, 0 = none */
    val storyRevivals = accounts.int("story_revivals")

    /** The number of the last chapter to play, 0 = no end. Every account is at another place. */
    val storyLastChapter = accounts.int("story_last_chapter")

    /** How many apples may still be eaten, by their kind: in the story, and to clear free quests and daily ones. Every account has its own. */
    val storyApples = accounts.apples("story_apples")
    val freeQuestApples = accounts.apples("free_quest_apples")

    private fun AccountBook.apples(key: String) = (RefillResourceEnum.entries - RefillResourceEnum.SQ).associateWith {
        int("${key}_${it.name.lowercase()}")
    }

    /** How often to clear each kind of daily quests, and the recommended level of the hardest one to try */
    val dailyQuests = DailyQuest.Kind.entries.associateWith { maker.int("daily_quests_${it.name.lowercase()}", 1) }
    val dailyLevel = maker.int("daily_level", 40)

    /** How often the quest that the player has opened is played. 0 = until the AP has run out */
    val battleTimes = maker.int("battle_times", 1)
    val isGimmickBattle = maker.bool("is_gimmick_battle")
    val isRehearsal = maker.bool("is_rehearsal")
    val fillsWeeklyMissions = maker.bool("fills_weekly_missions", true)
    val receivesMissionRewards = maker.bool("receives_mission_rewards", true)

    /** Which model of each kind plays: the key of a `BundledModel`, or [OWN_MODEL]. Empty = nobody has chosen */
    val models = AiModel.entries.associateWith { maker.string("laplace_model_${it.name.lowercase()}") }

    /** Of our own screens and of what lies over the game */
    val animations = maker.bool("laplace_animations", true)

    val clickWaitTime = maker.int("click_wait_time", 300)
    val clickDuration = maker.int("click_duration", 50)
    val clickDelay = maker.int("click_delay", 10)

    val swipeWaitTime = maker.int("swipe_wait_time", 700)
    val swipeDuration = maker.int("swipe_duration", 300)
    val swipeMultiplier = maker.int("swipe_multiplier", 100)

    val maxGoldEmberSetSize = maker.int("max_gold_ember_set_size", 1)
    val maxGoldEmberTotalCount = maker.int("max_gold_ember_total_count", 100)

    val stopAfterThisRun = maker.bool("stop_after_this_run")
    val skipServantFaceCardCheck = maker.bool("skip_servant_face_card_check")
    val treatSupportLikeOwnServant = maker.bool("treat_support_like_own_servant")

    val playBtnLocation = maker.serialized(
        "play_btn_location",
        serializer = object : Serializer<Location> {
            override fun deserialize(serialized: String) = try {
                val split = serialized.split(',')

                Location(split[0].toInt(), split[1].toInt())
            } catch (e: Exception) {
                Location()
            }

            override fun serialize(value: Location) = "${value.x},${value.y}"
        },
        default = Location(),
    )

    val gameAreaMode = maker.enum("game_area_mode", GameAreaMode.Default)
    val gameOffsetLeft = maker.int("game_offset_left", 0)
    val gameOffsetTop = maker.int("game_offset_top", 0)
    val gameOffsetRight = maker.int("game_offset_right", 0)
    val gameOffsetBottom = maker.int("game_offset_bottom", 0)

    val dirRoot = maker.string("dir_root")
    val supportImagesExtractedVersion = maker.int("support_images_extracted_version")

    var showGameServer = maker.serialized(
        key = "show_game_server",
        default = listOf(GameServers.default),
        serializer = object : Serializer<List<GameServer>> {
            private val separator = ","
            override fun deserialize(serialized: String): List<GameServer> {
                val values = serialized.split(separator)
                return values.mapNotNull { GameServers.deserialize(it) }
            }

            override fun serialize(value: List<GameServer>): String = value.joinToString(separator)
        },
    )

    private val battleConfigMap = mutableMapOf<String, BattleConfigCore>()

    fun forBattleConfig(id: String): BattleConfigCore = battleConfigMap.getOrPut(id) {
        BattleConfigCore(
            id,
            context,
        )
    }

    fun removeBattleConfig(id: String) = battleConfigMap.remove(id)

    private val perServerConfigPrefsMap = mutableMapOf<String, PerServerConfigPrefsCore>()

    fun forPerServerConfigPrefs(gameServer: GameServer): PerServerConfigPrefsCore =
        perServerConfigPrefsMap.getOrPut(gameServer.simple) {
            PerServerConfigPrefsCore(
                gameServer,
                context,
            )
        }

    val servantEnhancement = ServantEnhancementPrefsCore(maker)
}
