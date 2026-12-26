package io.github.fate_grand_automata.ui.launcher

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.remember
import androidx.compose.ui.Modifier
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.unit.dp
import io.github.fate_grand_automata.R
import io.github.fate_grand_automata.scripts.fgagent.AiFiles
import io.github.fate_grand_automata.scripts.fgagent.BattlePlan
import io.github.fate_grand_automata.scripts.fgagent.BattleSetupException

/** For the runs of the model. There is nothing to choose: it sees who fights, and it picks the support. */
@Composable
fun aiLauncher(
    files: AiFiles,
    response: ScriptLauncherResponse,
    modifier: Modifier = Modifier,
): ScriptLauncherResponseBuilder {
    val problem = remember {
        try {
            files.setup()?.let { BattlePlan(it, files.tables) }
            null
        } catch (e: BattleSetupException) {
            e.message.orEmpty()
        }
    }

    Column(
        verticalArrangement = Arrangement.spacedBy(12.dp),
        modifier = modifier
            .fillMaxWidth()
            .verticalScroll(rememberScrollState())
            .padding(16.dp),
    ) {
        if (problem == null) {
            Text(stringResource(R.string.ai_battle_sees_party), style = MaterialTheme.typography.bodyMedium)
        } else {
            Text(problem, color = MaterialTheme.colorScheme.error)
        }

        Text(
            stringResource(R.string.ai_battle_model, files.modelName),
            style = MaterialTheme.typography.bodySmall,
            color = MaterialTheme.colorScheme.onSurfaceVariant,
        )
    }

    return ScriptLauncherResponseBuilder(canBuild = { problem == null }, build = { response })
}
