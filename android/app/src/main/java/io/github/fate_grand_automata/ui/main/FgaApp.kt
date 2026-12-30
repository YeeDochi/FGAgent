package io.github.fate_grand_automata.ui.main

import android.content.Intent
import android.net.Uri
import androidx.activity.compose.LocalActivity
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.compose.animation.slideInHorizontally
import androidx.compose.animation.slideOutHorizontally
import androidx.compose.animation.togetherWith
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.systemBarsPadding
import androidx.compose.material3.adaptive.currentWindowAdaptiveInfoV2
import androidx.compose.material3.adaptive.layout.PaneScaffoldDirective
import androidx.compose.material3.adaptive.layout.calculatePaneScaffoldDirective
import androidx.compose.material3.adaptive.navigation.BackNavigationBehavior
import androidx.compose.material3.adaptive.navigation3.ListDetailSceneStrategy
import androidx.compose.material3.adaptive.navigation3.rememberListDetailSceneStrategy
import androidx.compose.runtime.Composable
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.unit.dp
import androidx.hilt.lifecycle.viewmodel.compose.hiltViewModel
import androidx.lifecycle.viewmodel.navigation3.rememberViewModelStoreNavEntryDecorator
import androidx.navigation3.runtime.NavBackStack
import androidx.navigation3.runtime.NavKey
import androidx.navigation3.runtime.entryProvider
import androidx.navigation3.runtime.rememberNavBackStack
import androidx.navigation3.runtime.rememberSaveableStateHolderNavEntryDecorator
import androidx.navigation3.ui.NavDisplay
import androidx.window.core.layout.WindowSizeClass
import io.github.fate_grand_automata.ui.FGATheme
import io.github.fate_grand_automata.ui.LocalNavigateBack
import io.github.fate_grand_automata.ui.battle_config_item.BattleConfigDestination
import io.github.fate_grand_automata.ui.battle_config_item.BattleConfigScreen
import io.github.fate_grand_automata.ui.battle_config_item.BattleConfigScreenViewModel
import io.github.fate_grand_automata.ui.battle_config_list.BattleConfigListScreen
import io.github.fate_grand_automata.ui.battle_config_list.NoConfigOpen
import io.github.fate_grand_automata.ui.card_priority.CardPriorityScreen
import io.github.fate_grand_automata.ui.card_priority.CardPriorityViewModel
import io.github.fate_grand_automata.ui.fine_tune.FineTuneScreen
import io.github.fate_grand_automata.ui.pref_support.PreferredSupportScreen
import io.github.fate_grand_automata.ui.pref_support.PreferredSupportViewModel
import io.github.fate_grand_automata.ui.pref_support.SupportViewModel
import io.github.fate_grand_automata.ui.settings.SettingsScreen
import io.github.fate_grand_automata.ui.skill_maker.SkillMakerActivity
import io.github.fate_grand_automata.ui.spam.SpamScreen
import io.github.fate_grand_automata.ui.spam.SpamScreenViewModel
import io.github.fate_grand_automata.util.OpenDocTreePersistable

/**
 * How many panes fit side by side, by Material's window size classes. Screens shorter than 480dp,
 * like landscape phones, get one pane even when they are wide.
 */
@Composable
private fun paneScaffoldDirective(): PaneScaffoldDirective {
    val windowAdaptiveInfo = currentWindowAdaptiveInfoV2()
    val directive = calculatePaneScaffoldDirective(windowAdaptiveInfo)
    val tallEnough = windowAdaptiveInfo.windowSizeClass
        .isHeightAtLeastBreakpoint(WindowSizeClass.HEIGHT_DP_MEDIUM_LOWER_BOUND)

    return if (tallEnough) {
        directive
    } else {
        directive.copy(maxHorizontalPartitions = 1, horizontalPartitionSpacerSize = 0.dp)
    }
}

@Composable
fun FgaApp(vm: MainScreenViewModel, supportVm: SupportViewModel) {
    val context = LocalContext.current
    val backStack = rememberNavBackStack(Route.Home)

    // Waits for the folder that the user has to choose first. Without a script it's the list of them
    var wantedScript by rememberSaveable { mutableStateOf<String?>(null) }

    fun openWanted() {
        val id = wantedScript

        if (id == null) {
            backStack.add(Route.BattleConfigList)
        } else {
            backStack.openBattleConfig(id)
        }
    }

    val pickFolderForBattleConfigs = rememberLauncherForActivityResult(OpenDocTreePersistable()) {
        if (it != null) {
            vm.storageProvider.setRoot(it)
            openWanted()
        }
    }

    fun openScripts(id: String?) {
        wantedScript = id
        if (vm.ensureRootDir(context) { pickFolderForBattleConfigs.launch(Uri.EMPTY) }) openWanted()
    }

    LaunchedEffect(vm.isAccountAsked) {
        if (vm.isAccountAsked) while (backStack.size > 1) backStack.removeLastOrNull()
    }

    // Every screen but the first one can be left, so its Heading gets a back arrow
    val navigateBack: (() -> Unit)? = if (backStack.size > 1) {
        { backStack.removeLastOrNull() }
    } else {
        null
    }

    FGATheme {
        CompositionLocalProvider(LocalNavigateBack provides navigateBack) {
            FgaNavDisplay(
                backStack = backStack,
                paneDirective = paneScaffoldDirective(),
                vm = vm,
                supportVm = supportVm,
                navigate = {
                    when (it) {
                        MainScreenDestination.FgaSettings -> backStack.add(Route.Settings)
                        MainScreenDestination.FgaScripts -> openScripts(null)
                        is MainScreenDestination.FgaScript -> openScripts(it.id)
                    }
                },
                modifier = Modifier
                    .fillMaxSize(),
            )
        }
    }
}

@Composable
private fun FgaNavDisplay(
    backStack: NavBackStack<NavKey>,
    paneDirective: PaneScaffoldDirective,
    vm: MainScreenViewModel,
    supportVm: SupportViewModel,
    navigate: (MainScreenDestination) -> Unit,
    modifier: Modifier = Modifier,
) {
    val context = LocalContext.current
    val activity = LocalActivity.current

    // Returns no scene when only one pane fits, so smaller screens show one entry at a time
    val listDetailStrategy = rememberListDetailSceneStrategy<NavKey>(
        // Back closes the open config; the default would leave the list too, since both panes stay
        backNavigationBehavior = BackNavigationBehavior.PopLatest,
        directive = paneDirective,
    )

    NavDisplay(
        modifier = modifier,
        backStack = backStack,
        onBack = { backStack.removeLastOrNull() },
        sceneStrategies = listOf(listDetailStrategy),
        entryDecorators = listOf(
            rememberSaveableStateHolderNavEntryDecorator(),
            rememberViewModelStoreNavEntryDecorator(),
        ),
        transitionSpec = {
            // slide in from right
            slideInHorizontally(initialOffsetX = { it }) togetherWith
                slideOutHorizontally(targetOffsetX = { -it })
        },
        popTransitionSpec = {
            // slide out to right
            slideInHorizontally(initialOffsetX = { -it }) togetherWith
                slideOutHorizontally(targetOffsetX = { it })
        },
        predictivePopTransitionSpec = {
            // slide out to right
            slideInHorizontally(initialOffsetX = { -it }) togetherWith
                slideOutHorizontally(targetOffsetX = { it })
        },
        entryProvider = entryProvider {
            // The pages of Laplace go to the edges of the screen
            entry<Route.Home> {
                MainScreen(
                    vm = vm,
                    navigate = navigate,
                    onLeave = { activity?.moveTaskToBack(true) },
                )
            }
            entry<Route.BattleConfigList>(
                metadata = ListDetailSceneStrategy.listPane(detailPlaceholder = { NoConfigOpen() }),
            ) {
                InsideSystemBars {
                    BattleConfigListScreen(
                        vm = hiltViewModel(),
                        openConfig = (backStack.lastOrNull() as? Route.BattleConfigItem)?.id,
                        navigate = { backStack.openBattleConfig(it) },
                        closeConfig = { backStack.closeBattleConfig() },
                    )
                }
            }
            entry<Route.Settings> {
                InsideSystemBars {
                    SettingsScreen(
                        vm = hiltViewModel(),
                        navigateToFineTune = { backStack.add(Route.FineTune) },
                    )
                }
            }
            entry<Route.FineTune> {
                InsideSystemBars {
                    FineTuneScreen(
                        vm = hiltViewModel(),
                    )
                }
            }
            entry<Route.BattleConfigItem>(
                // Opened from the pages of Laplace, there is no list to stand beside
                metadata = if (Route.BattleConfigList in backStack) {
                    ListDetailSceneStrategy.detailPane()
                } else {
                    emptyMap()
                },
            ) { key ->
                /* A new one enters the list here. Also when Android has ended the activity meanwhile, which
                 * deletes a config without a name, while the editor comes back. */
                LaunchedEffect(key.id) { vm.prefs.addBattleConfig(key.id) }

                InsideSystemBars {
                    val id = key.id

                    BattleConfigScreen(
                        vm = hiltViewModel<BattleConfigScreenViewModel, BattleConfigScreenViewModel.Factory>(
                            creationCallback = { it.create(id) },
                        ),
                        navigate = {
                            when (it) {
                                BattleConfigDestination.Back -> backStack.removeLastOrNull()

                                BattleConfigDestination.CardPriority ->
                                    backStack.add(Route.CardPriority(id))

                                is BattleConfigDestination.Other -> backStack.openBattleConfig(it.id)

                                BattleConfigDestination.PreferredSupport ->
                                    backStack.add(Route.PreferredSupport(id))

                                BattleConfigDestination.SkillMaker -> {
                                    val intent = Intent(context, SkillMakerActivity::class.java).apply {
                                        putExtra(Route.BattleConfig.ID_ARG, id)
                                    }

                                    context.startActivity(intent)
                                }

                                BattleConfigDestination.Spam -> backStack.add(Route.Spam(id))
                            }
                        },
                    )
                }
            }
            entry<Route.CardPriority> { key ->
                InsideSystemBars {
                    CardPriorityScreen(
                        vm = hiltViewModel<CardPriorityViewModel, CardPriorityViewModel.Factory>(
                            creationCallback = { it.create(key.id) },
                        ),
                    )
                }
            }
            entry<Route.PreferredSupport> { key ->
                InsideSystemBars {
                    PreferredSupportScreen(
                        vm = hiltViewModel<PreferredSupportViewModel, PreferredSupportViewModel.Factory>(
                            creationCallback = { it.create(key.id) },
                        ),
                        supportVm = supportVm,
                    )
                }
            }
            entry<Route.Spam> { key ->
                InsideSystemBars {
                    SpamScreen(
                        vm = hiltViewModel<SpamScreenViewModel, SpamScreenViewModel.Factory>(
                            creationCallback = { it.create(key.id) },
                        ),
                    )
                }
            }
        },
    )
}

/** FGA's own screens don't draw behind the system bars. */
@Composable
private fun InsideSystemBars(content: @Composable () -> Unit) {
    Box(
        modifier = Modifier
            .fillMaxSize()
            .systemBarsPadding(),
    ) {
        content()
    }
}

/**
 * Opens a config above the list, in place of the config open before and any of its child screens
 * (Card Priority, etc.). On large screens the list stays visible beside it.
 */
private fun NavBackStack<NavKey>.openBattleConfig(id: String) {
    closeBattleConfig()
    add(Route.BattleConfigItem(id))
}

/**
 * Removes everything above the list, such as the config open beside it on large screens. The first
 * screen has a list of its own.
 */
private fun NavBackStack<NavKey>.closeBattleConfig() {
    val listIndex = indexOfLast { it is Route.BattleConfigList || it is Route.Home }
    check(listIndex >= 0) { "No list of battle configs on the back stack" }
    subList(listIndex + 1, size).clear()
}
