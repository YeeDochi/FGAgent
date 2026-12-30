package io.github.fate_grand_automata.ui.laplace

import android.content.Context
import android.net.Uri
import android.provider.DocumentsContract
import android.provider.DocumentsContract.Document
import androidx.documentfile.provider.DocumentFile
import dagger.hilt.android.qualifiers.ApplicationContext
import io.github.fate_grand_automata.SupportImageKind
import io.github.fate_grand_automata.prefs.core.PrefsCore
import io.github.fate_grand_automata.scripts.prefs.IPreferences
import io.github.fate_grand_automata.util.StorageProvider
import io.github.fate_grand_automata.util.SupportImageExtractor
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.put
import timber.log.Timber
import java.io.IOException
import java.util.UUID
import javax.inject.Inject
import javax.inject.Singleton

/** Brings over the battle scripts and support pictures of an FGA. Android only lets us at them through a folder that the user chooses. */
@Singleton
class FgaImport @Inject constructor(
    @param:ApplicationContext private val context: Context,
    private val prefs: IPreferences,
    private val prefsCore: PrefsCore,
    private val storage: StorageProvider,
) {
    // It goes on when the phone is turned
    private val scope = CoroutineScope(SupervisorJob() + Dispatchers.Main)

    @Volatile
    private var isBusy = false

    /** What came of the last one */
    @Volatile
    private var result: String? = null

    /** How many are over, because the same can come of two of them */
    @Volatile
    private var imports = 0

    /** Has to be called on the main thread. @param onChange when it has begun, and when it is over */
    fun start(folder: Uri, onChange: () -> Unit) {
        if (isBusy) return
        isBusy = true
        onChange()

        scope.launch {
            result = try {
                import(folder)
            } catch (e: Exception) {
                Timber.e(e, "The folder of FGA can't be imported")
                "가져오다가 멈췄습니다. 폴더를 다시 골라 주세요"
            }
            ++imports
            // Last, so that nobody takes the result of the one before for this one
            isBusy = false
            onChange()
        }
    }

    private suspend fun import(uri: Uri): String {
        val chosen = document(uri)
        val folder = withContext(Dispatchers.IO) { entries(chosen) }
        val files = FgaFolder.scripts(folder)
        val support = withContext(Dispatchers.IO) { FgaFolder.support(folder) }
        // Before anything is changed. The wrong folder must not become ours
        if (files.isEmpty() && support == null) return FgaFolder.NOTHING

        if (!hasRoot() && support != null) {
            if (FgaFolder.isSupport(folder)) return FgaFolder.TOO_DEEP
            share(uri)
        }

        return withContext(Dispatchers.IO) {
            val scripts = FgaFolder.addScripts(files, prefs.battleConfigs.map { it.export() }) {
                val id = UUID.randomUUID().toString()
                // Into the list only with its data, because the editor deletes those without a name
                prefs.forBattleConfig(id).import(it)
                prefs.addBattleConfig(id)
            }

            val isShared = storage.rootUri == chosen
            val pictures = when {
                support == null -> null
                isShared -> FgaFolder.Pictures(0, 0, 0)
                else -> copy(support)
            }

            FgaFolder.report(scripts, pictures, isShared)
        }
    }

    /** We use the folder of FGA too, as long as we have none. So the user needs to choose only one. */
    private fun share(uri: Uri) {
        val isAnother = prefsCore.dirRoot.get() != uri.toString()
        storage.setRoot(uri)
        // Its pictures are there. Otherwise the next start of the app would lay the usual ones over those of the user
        if (isAnother) storage.markSupportImagesExtracted()
    }

    private suspend fun copy(support: List<FolderEntry>): FgaFolder.Pictures {
        val isNew = storage.shouldExtractSupportImages
        // Those that come with the app. They would lie over the ones of the user if this was done later
        if (isNew) SupportImageExtractor(context, storage).extract()
        val here = here()

        return SupportImageKind.entries.map { kind ->
            val writer = storage.supportImageWriter(kind)
            FgaFolder.copyPictures(support.of(kind), here.of(kind), replaces = isNew) { name, picture ->
                writer.write(name).use { it.write(picture) }
            }
        }.reduce { a, b -> a + b }
    }

    /**
     * Whether we have a folder, also after the next start. A folder that was just chosen can be opened until then even if
     * Android has forgotten that we may, as it does when the app is installed anew.
     */
    private fun hasRoot(): Boolean {
        val root = prefsCore.dirRoot.get()

        return context.contentResolver.persistedUriPermissions.any {
            it.uri.toString() == root && it.isWritePermission
        } &&
            storage.rootUri?.let { DocumentFile.fromTreeUri(context, it) }?.exists() == true
    }

    private fun here() = storage.rootUri?.takeIf { hasRoot() }?.let { FgaFolder.support(entries(it)) }.orEmpty()

    private fun List<FolderEntry>.of(kind: SupportImageKind) = find {
        it.isFolder && it.name == when (kind) {
            SupportImageKind.Servant -> "servant"
            SupportImageKind.CE -> "ce"
            SupportImageKind.Friend -> "friend"
        }
    }?.entries?.invoke().orEmpty()

    /** The document of a folder that was chosen, so that all of them can be asked in the same way */
    private fun document(tree: Uri) =
        DocumentsContract.buildDocumentUriUsingTree(tree, DocumentsContract.getTreeDocumentId(tree))

    /** One query for the whole folder. `DocumentFile` needs several for each file, and there may be thousands. */
    private fun entries(folder: Uri): List<FolderEntry> {
        val children =
            DocumentsContract.buildChildDocumentsUriUsingTree(folder, DocumentsContract.getDocumentId(folder))
        val columns = arrayOf(
            Document.COLUMN_DOCUMENT_ID,
            Document.COLUMN_DISPLAY_NAME,
            Document.COLUMN_MIME_TYPE,
            Document.COLUMN_SIZE,
        )
        val cursor = context.contentResolver.query(children, columns, null, null, null)
            ?: throw IOException("The folder can't be listed")

        return cursor.use {
            buildList {
                while (it.moveToNext()) {
                    val uri = DocumentsContract.buildDocumentUriUsingTree(folder, it.getString(0))
                    add(
                        FolderEntry(
                            name = it.getString(1).orEmpty(),
                            isFolder = it.getString(2) == Document.MIME_TYPE_DIR,
                            size = it.getLong(3),
                            entries = { entries(uri) },
                            read = { read(uri) },
                        ),
                    )
                }
            }
        }
    }

    private fun read(uri: Uri) = context.contentResolver.openInputStream(uri)?.use { it.readBytes() }
        ?: throw IOException("The file can't be opened")

    /** The user has read what came of it. */
    fun forgetResult() {
        result = null
    }

    /** For the page. The names in here are those of `app.js`. */
    fun toJson() = buildJsonObject {
        put("busy", isBusy)
        put("result", result)
        put("imports", imports)
    }

    /** The names of the support pictures that are here, or `null` if that can't be told now */
    fun supportPictures(): Map<SupportImageKind, Set<String>>? {
        if (isBusy) return null

        return try {
            val here = here()
            SupportImageKind.entries.associateWith { kind -> here.of(kind).map { it.name }.toSet() }
        } catch (e: Exception) {
            Timber.w(e, "The support pictures can't be listed")
            null
        }
    }
}
