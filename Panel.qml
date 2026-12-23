import QtQuick
import QtQuick.Controls
import Quickshell
import Quickshell.Io
import qs.Commons
import qs.Commons as Commons
import qs.Ui

// The Internet Print — Native Omarchy broadsheet popup panel.
// Watches state.json written atomically by tip_cli.py
// via inotify (FileView) for instant zero-polling synchronization.
Panel {
  id: root
  moduleName: "vedant.the-internet-print"
  ipcTarget: "vedant.the-internet-print"
  manageIpc: false

  property var anchorItem: null
  property var hostWidget: null
  readonly property var barIdentity: hostWidget || root

  readonly property color foreground: bar ? bar.foreground : Commons.Color.foreground
  readonly property color surface: Commons.Color.popups.background
  readonly property color accent: Commons.Color.accent
  readonly property color urgent: bar ? bar.urgent : Commons.Color.urgent
  readonly property string uiFont: bar ? bar.fontFamily : Style.font.family

  function alpha(c, a) { return Qt.rgba(c.r, c.g, c.b, a) }
  readonly property color dim: alpha(foreground, 0.62)
  readonly property color muted: alpha(foreground, 0.44)
  readonly property color hairline: alpha(foreground, 0.16)
  readonly property color strongRule: alpha(foreground, 0.72)

  FontLoader {
    id: mastheadFont
    source: Qt.resolvedUrl("assets/Chomsky.ttf")
  }
  FontLoader {
    id: serifFont
    source: Qt.resolvedUrl("assets/SourceSerif4.ttf")
  }

  readonly property string mastheadFamily: mastheadFont.status === FontLoader.Ready ? mastheadFont.name : "serif"
  readonly property string serifFamily: serifFont.status === FontLoader.Ready ? serifFont.name : "Georgia"

  readonly property string backendScript: Qt.resolvedUrl("backend/tip_cli.py").toString().replace("file://", "")
  readonly property string stateFilePath: (Quickshell.env("XDG_CACHE_HOME") || Quickshell.env("HOME") + "/.cache") + "/the-internet-print/state.json"

  // Live reactive state loaded from state.json
  property var stateData: ({
    totalCount: 0,
    selectedCount: 0,
    selectedUrlCount: 0,
    totalReadingMin: 0,
    allReadingMin: 0,
    maxUrlsPerEdition: 10,
    batchCount: 1,
    articles: [],
    collectedCanonicalUrls: [],
    canUndoRemove: false,
    lastRemovedTitle: "",
    editions: [],
    latestEdition: null,
    hasUnreadEdition: false,
    settings: {},
    discover: { topic: "All", stories: [], fetchedAt: "", error: "" },
    siteUrl: "https://theinternetprint.site"
  })

  // UI view state
  property string activeTab: "my_print" // "my_print" | "morning" | "discover" | "archive"
  property string activeOverlay: ""     // "" | "preview" | "settings" | "onboarding"
  property bool onboardingChecked: false
  property bool installingShortcuts: false
  property var previewArticle: null
  property bool showPasteBox: false
  property int selectedBatch: 1
  property int focusedArticleIndex: 0
  property int expandedEditionId: -1
  property string discoverTopic: "All"
  property string customSubredditInput: ""

  // Async feedback state
  property bool generating: false
  property bool discovering: false
  property bool retryingImport: false
  property string statusBanner: ""
  property string statusTone: "info" // "info" | "ok" | "error"
  property var cmdQueue: []
  property bool cmdBusy: false

  // Exposed properties for BarWidget
  readonly property int totalCount: Number(stateData.totalCount || 0)
  readonly property int selectedCount: Number(stateData.selectedCount || 0)
  readonly property int selectedUrlCount: Number(stateData.selectedUrlCount || 0)
  readonly property int totalReadingMin: Number(stateData.totalReadingMin || 0)
  readonly property int allReadingMin: Number(stateData.allReadingMin || 0)
  readonly property int batchCount: Math.max(1, Number(stateData.batchCount || 1))
  readonly property var articles: stateData.articles || []
  readonly property var editions: stateData.editions || []
  readonly property var latestEdition: stateData.latestEdition || null
  readonly property bool hasUnreadEdition: stateData.hasUnreadEdition === true
  readonly property bool shortcutsInstalled: stateData.shortcutsInstalled === true
  readonly property var prefs: stateData.settings || ({})
  readonly property bool onboardingComplete: prefs.onboardingComplete === true
  readonly property bool showBarCount: prefs.showBarCount !== undefined ? Boolean(prefs.showBarCount) : Boolean(root.setting("showBarCount", true))
  readonly property string mastheadTitle: {
    var name = String(prefs.mastheadName || root.setting("mastheadName", "The Internet Print") || "The Internet Print")
    if (String(prefs.lang || "en") === "hi" && name === "The Internet Print") return "द इंटरनेट प्रिंट"
    return name
  }
  readonly property string latestEditionStatus: {
    if (!latestEdition) return ""
    var pages = latestEdition.actualPages > 0
      ? latestEdition.actualPages + "p"
      : (latestEdition.estimatedPages > 0 ? "~" + latestEdition.estimatedPages + "p est." : "")
    var prefix = latestEdition.isUnread ? "New edition ready" : "Latest edition"
    return prefix + ": " + latestEdition.storyCount + " stories" + (pages !== "" ? " · " + pages : "")
  }

  readonly property var discoverTopics: ["All", "AI", "Hacker News", "Tech", "Politics", "Economy", "Pop culture", "हिन्दी", "Reddit"]
  readonly property var preferredTopicsList: Array.isArray(prefs.preferredTopics) ? prefs.preferredTopics : ["AI", "Hacker News", "Tech"]

  function formattedDate() {
    var now = new Date()
    var days = ["Sunday", "Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday"]
    var months = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"]
    return days[now.getDay()] + ", " + months[now.getMonth()] + " " + now.getDate()
  }

  function formatEditionDate(iso) {
    if (!iso) return ""
    var d = new Date(iso)
    if (isNaN(d.getTime())) return String(iso).slice(0, 10)
    var months = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]
    var hh = String(d.getHours()).padStart(2, "0")
    var mm = String(d.getMinutes()).padStart(2, "0")
    return months[d.getMonth()] + " " + d.getDate() + " · " + hh + ":" + mm
  }

  function padTwo(n) {
    return n < 10 ? "0" + n : String(n)
  }

  function isUrlCollected(url) {
    var list = stateData.collectedCanonicalUrls || []
    if (!url || list.length === 0) return false
    var clean = String(url).trim().replace(/#.*$/, "").replace(/\/+$/, "").toLowerCase().replace("://www.", "://")
    for (var i = 0; i < list.length; i++) {
      var c = String(list[i] || "").toLowerCase()
      if (c === clean || c.indexOf(clean) === 0) return true
    }
    return false
  }

  function showNotice(msg, tone) {
    statusBanner = String(msg || "")
    statusTone = tone || "info"
    if (statusBanner !== "") bannerTimer.restart()
  }

  function applyStateJson(raw) {
    var trimmed = String(raw || "").trim()
    if (trimmed === "") return
    try {
      var parsed = JSON.parse(trimmed)
      if (parsed && typeof parsed === "object" && parsed.articles !== undefined) {
        stateData = parsed
        if (!onboardingChecked && parsed.settings && parsed.settings.onboardingComplete === false) {
          onboardingChecked = true
          if (activeOverlay === "") activeOverlay = "onboarding"
        } else if (parsed.settings && parsed.settings.onboardingComplete === true) {
          onboardingChecked = true
        }
        if (selectedBatch > batchCount) selectedBatch = batchCount
        if (previewArticle && previewArticle.id) {
          for (var i = 0; i < articles.length; i++) {
            if (articles[i].id === previewArticle.id) {
              previewArticle = articles[i]
              break
            }
          }
        }
      }
    } catch (e) {
      console.warn("The Internet Print: failed to parse state:", e)
    }
  }

  // Zero-polling reactive watcher on state.json
  FileView {
    id: stateFile
    path: root.stateFilePath
    watchChanges: true
    preload: true
    printErrors: false
    onFileChanged: reload()
    onLoaded: root.applyStateJson(text())
    onLoadFailed: root.refresh()
  }

  // Serialized short CLI queue (add/remove/reorder/settings)
  function enqueueCli(args, onDone) {
    cmdQueue.push({ args: args, onDone: onDone || null })
    if (!cmdBusy) pumpCli()
  }

  function pumpCli() {
    if (cmdBusy || cmdQueue.length === 0) return
    cmdBusy = true
    var item = cmdQueue.shift()
    cliProc.currentCallback = item.onDone
    cliProc.command = ["python3", root.backendScript].concat(item.args)
    cliProc.running = true
  }

  Process {
    id: cliProc
    property var currentCallback: null
    property string lastOut: ""
    stdout: StdioCollector {
      waitForEnd: true
      onStreamFinished: cliProc.lastOut = text
    }
    stderr: StdioCollector {
      waitForEnd: true
      onStreamFinished: if (text.trim() !== "") console.warn("tip-cli:", text.trim())
    }
    onExited: function(exitCode) {
      var cb = cliProc.currentCallback
      var out = cliProc.lastOut
      cliProc.currentCallback = null
      cliProc.lastOut = ""
      root.cmdBusy = false
      stateFile.reload()
      if (cb) {
        try { cb(exitCode, out) } catch (e) { console.warn("tip-cli cb:", e) }
      }
      Qt.callLater(root.pumpCli)
    }
  }

  Timer {
    id: generationWatchdog
    interval: 90000  // Allow cleanup after the 75-second MCP deadline.
    onTriggered: {
      if (genProc.running) {
        genProc.timedOut = true
        genProc.signal(9)
      }
    }
  }

  // Dedicated process for newspaper generation (never blocks local collection edits)
  Process {
    id: genProc
    property bool timedOut: false
    property string outBuf: ""
    stdout: StdioCollector {
      waitForEnd: true
      onStreamFinished: genProc.outBuf = text
    }
    stderr: StdioCollector {
      waitForEnd: true
      onStreamFinished: if (text.trim() !== "") console.warn("tip-cli generate:", text.trim())
    }
    onExited: function(exitCode) {
      generationWatchdog.stop()
      root.generating = false
      stateFile.reload()
      if (genProc.timedOut) {
        genProc.outBuf = ""
        root.showNotice("Generation timed out. Check Archive before retrying.", "error")
        return
      }
      try {
        var res = JSON.parse(String(genProc.outBuf || "{}"))
        if (res.status === "ok" && res.edition) {
          var pagesLabel = res.edition.estimatedPages > 0 ? " · ~" + res.edition.estimatedPages + "p est." : ""
          var warn = (res.warnings && res.warnings.length > 0) ? " " + res.warnings[0] : ""
          root.showNotice("Edition ready (" + res.edition.storyCount + " stories" + pagesLabel + ")." + warn, "ok")
          Qt.openUrlExternally(res.edition.editionUrl)
        } else {
          root.showNotice(res.error || "Could not generate newspaper. Your articles were preserved.", "error")
        }
      } catch (e) {
        root.showNotice("Generation failed (exit " + exitCode + "). Your articles were preserved.", "error")
      }
      genProc.outBuf = ""
    }
  }

  // Dedicated process for Discover feed fetching
  Process {
    id: discoverProc
    property string outBuf: ""
    stdout: StdioCollector {
      waitForEnd: true
      onStreamFinished: discoverProc.outBuf = text
    }
    onExited: function() {
      root.discovering = false
      stateFile.reload()
      try {
        var res = JSON.parse(String(discoverProc.outBuf || "{}"))
        if (res.error) root.showNotice("Discover: " + res.error, "error")
      } catch (e) {}
      discoverProc.outBuf = ""
    }
  }

  Timer {
    id: bannerTimer
    interval: 5500
    onTriggered: root.statusBanner = ""
  }

  // High-level actions
  function refresh() {
    enqueueCli(["status"])
  }

  function open() {
    controller.show()
    stateFile.reload()
    if (activeTab === "discover" && (stateData.discover.stories || []).length === 0) {
      fetchDiscover(discoverTopic)
    }
  }

  function close() {
    showPasteBox = false
    activeOverlay = ""
    controller.hide()
  }

  function toggle() { opened ? close() : open() }

  function openSettings() {
    settingsView.loadFromSettings(root.prefs)
    activeOverlay = "settings"
    if (!opened) controller.show()
    stateFile.reload()
  }

  function openGuide() {
    activeOverlay = "onboarding"
    if (!opened) controller.show()
    stateFile.reload()
  }

  function completeOnboarding() {
    onboardingChecked = true
    activeOverlay = ""
    if (!root.onboardingComplete) {
      saveSettingsPatch({ onboardingComplete: true }, false)
    }
  }

  property string shortcutWarning: ""

  function installShortcutsFromModal() {
    if (installingShortcuts) return
    installingShortcuts = true
    enqueueCli(["install-shortcuts"], function(code, out) {
      root.installingShortcuts = false
      var result = {}
      try { result = JSON.parse(out) } catch (e) {}
      if (code !== 0 || !result.installed) {
        root.shortcutWarning = result.error || "Could not install shortcuts. Check bindings.lua."
      } else if (result.installed.indexOf("ALT + P") === -1) {
        root.shortcutWarning = "Alt+P is already in use. Your existing binding was kept."
      } else {
        root.shortcutWarning = ""
        root.showNotice("Hyprland shortcuts installed — press Alt+P on any article!", "ok")
      }
    })
  }

  function switchPanel(direction) {
    if (bar && typeof bar.switchPanelFrom === "function") return bar.switchPanelFrom(barIdentity, direction)
    return false
  }

  function addFromClipboard() {
    enqueueCli(["add-clipboard"], function(code, out) {
      try {
        var res = JSON.parse(out || "{}")
        if (res.addedCount > 0) {
          root.showNotice(res.addedCount === 1 ? "Added: " + res.added[0].title : "Added " + res.addedCount + " articles from clipboard.", "ok")
        } else if (res.duplicateCount > 0) {
          root.showNotice("Already in your collection: " + res.duplicates[0].title, "info")
        } else {
          root.showNotice("No article URL found in clipboard.", "error")
        }
      } catch (e) {
        root.showNotice("Could not read clipboard.", "error")
      }
    })
  }

  function addPastedUrls() {
    var raw = pasteInput.text.trim()
    if (raw === "") return
    pasteInput.text = ""
    showPasteBox = false
    enqueueCli(["add-urls", "--text", raw], function(code, out) {
      try {
        var res = JSON.parse(out || "{}")
        if (res.addedCount > 0) {
          root.showNotice("Added " + res.addedCount + (res.addedCount === 1 ? " article." : " articles."), "ok")
        } else if (res.duplicateCount > 0) {
          root.showNotice("Already in your collection.", "info")
        } else {
          root.showNotice("No valid http/https URLs found.", "error")
        }
      } catch (e) {
        root.showNotice("Could not add URLs.", "error")
      }
    })
  }

  function addDiscoverStory(story) {
    if (!story || !story.url) return
    enqueueCli([
      "add",
      "--url", String(story.url),
      "--title", String(story.title || ""),
      "--source", String(story.source || ""),
      "--author", String(story.author || ""),
      "--summary", String(story.summary || ""),
      "--kind", "article",
      "--extraction-status", "pending"
    ], function(code, out) {
      try {
        var res = JSON.parse(out || "{}")
        if (res.status === "added") root.showNotice("Added to My Print: " + res.article.title, "ok")
        else root.showNotice("Already in My Print.", "info")
      } catch (e) {}
    })
  }

  function toggleSelect(articleId) { enqueueCli(["toggle-select", String(articleId)]) }
  function selectAll(flag) { enqueueCli(["select-all", flag ? "1" : "0"]) }
  function reorder(articleId, dir) { enqueueCli(["reorder", String(articleId), dir]) }
  function removeArticle(articleId) { enqueueCli(["remove", String(articleId)]) }
  function undoRemove() {
    enqueueCli(["undo-remove"], function(code, out) {
      try {
        var res = JSON.parse(out || "{}")
        if (res.status === "restored") root.showNotice("Restored: " + res.article.title, "ok")
      } catch (e) {}
    })
  }

  function retryImport(articleId) {
    if (retryingImport) return
    retryingImport = true
    enqueueCli(["retry-import", String(articleId)], function(code, out) {
      root.retryingImport = false
      try {
        var res = JSON.parse(out || "{}")
        if (res.status === "ok") root.showNotice("Imported full text for " + res.article.title, "ok")
        else root.showNotice(res.error || "Import failed — URL preserved.", "error")
      } catch (e) {}
    })
  }

  function generate(mode) {
    if (generating || genProc.running) return
    generating = true
    var args = ["python3", root.backendScript, "generate", "--mode", mode, "--batch", String(selectedBatch)]
    genProc.command = args
    genProc.timedOut = false
    generationWatchdog.restart()
    genProc.running = true
  }

  function fetchDiscover(topic) {
    if (discoverProc.running) return
    discoverTopic = topic || "All"
    discovering = true
    var args = ["python3", root.backendScript, "discover", "--topic", discoverTopic, "--limit", "14"]
    var subs = customSubredditInput.trim()
    if (discoverTopic === "Reddit" && subs !== "") {
      args.push("--subreddits", subs)
    } else if (discoverTopic === "Reddit" && Array.isArray(prefs.customSubreddits) && prefs.customSubreddits.length > 0) {
      args.push("--subreddits", prefs.customSubreddits.join(","))
    }
    discoverProc.command = args
    discoverProc.running = true
  }

  function togglePreferredTopic(topic) {
    var current = preferredTopicsList.slice()
    var idx = current.indexOf(topic)
    if (idx >= 0) current.splice(idx, 1)
    else current.push(topic)
    saveSettingsPatch({ preferredTopics: current }, false)
  }

  function saveSettingsPatch(patch, closeOverlay) {
    enqueueCli(["settings-set", "--json", JSON.stringify(patch)], function(code, out) {
      if (code === 0) {
        settingsView.saveError = ""
        if (closeOverlay !== false) {
          root.activeOverlay = ""
          root.showNotice("Preferences saved.", "ok")
        }
      } else {
        var msg = "Could not save preferences."
        try { msg = JSON.parse(out).error || msg } catch (e) {}
        if (root.activeOverlay === "settings") settingsView.saveError = msg
        else root.showNotice(msg, "error")
      }
    })
  }

  function openEdition(ed) {
    if (!ed) return
    enqueueCli(["open-edition", String(ed.id)])
  }

  function copyLink(url) {
    if (!url) return
    if (bar) bar.run("printf %s " + Util.shellQuote(url) + " | wl-copy")
    showNotice("Copied edition link.", "ok")
  }

  function deleteEdition(ed) {
    if (!ed) return
    enqueueCli(["delete-edition", String(ed.id)], function() {
      root.showNotice("Removed edition from archive.", "info")
    })
  }

  function openPreview(article) {
    previewArticle = article
    activeOverlay = "preview"
  }

  Component.onCompleted: {
    refresh()
  }

  // Reusable thin tab button with traditional ink underline
  component EditorialTab: Item {
    id: et
    property string label: ""
    property bool active: false
    signal clicked()

    implicitWidth: etLabel.implicitWidth + Style.space(6)
    implicitHeight: Style.space(28)

    Text {
      id: etLabel
      anchors.horizontalCenter: parent.horizontalCenter
      anchors.verticalCenter: parent.verticalCenter
      text: et.label
      textFormat: Text.PlainText
      color: et.active ? root.foreground : root.dim
      font.family: root.uiFont
      font.pixelSize: Style.font.bodySmall
      font.weight: et.active ? Font.DemiBold : Font.Normal
    }

    Rectangle {
      visible: et.active
      anchors.left: parent.left
      anchors.right: parent.right
      anchors.bottom: parent.bottom
      height: 2
      color: root.accent
    }

    MouseArea {
      anchors.fill: parent
      cursorShape: Qt.PointingHandCursor
      onClicked: et.clicked()
    }
  }

  // Compact icon-only inline row control
  component TinyAction: Item {
    id: ta
    property string label: ""
    property string tip: ""
    property bool danger: false
    property bool enabledAction: true
    signal triggered()

    implicitWidth: Math.max(Style.space(20), taText.implicitWidth + Style.space(6))
    implicitHeight: Style.space(22)
    opacity: enabledAction ? (taHover.containsMouse ? 1.0 : 0.65) : 0.25

    Rectangle {
      anchors.fill: parent
      radius: 2
      color: taHover.containsMouse && ta.enabledAction
        ? root.alpha(ta.danger ? root.urgent : root.foreground, 0.12)
        : "transparent"
    }

    Text {
      id: taText
      anchors.centerIn: parent
      text: ta.label
      textFormat: Text.PlainText
      color: ta.danger && taHover.containsMouse ? root.urgent : root.foreground
      font.family: root.uiFont
      font.pixelSize: Style.font.caption
    }

    MouseArea {
      id: taHover
      anchors.fill: parent
      hoverEnabled: true
      cursorShape: ta.enabledAction ? Qt.PointingHandCursor : Qt.ArrowCursor
      onClicked: if (ta.enabledAction) ta.triggered()
    }

    PanelToolTip {
      visible: taHover.containsMouse && ta.tip !== ""
      text: ta.tip
      fontFamily: root.uiFont
    }
  }

  KeyboardPanel {
    id: panel
    anchorItem: root.anchorItem
    owner: root.barIdentity
    bar: root.bar
    open: root.opened
    focusTarget: keyCatcher
    contentWidth: panel.fittedContentWidth(Style.space(456), Style.space(496))
    contentHeight: panel.fittedContentHeight(
      root.activeOverlay !== "" ? Style.space(580) : Math.max(Style.space(420), mainColumn.implicitHeight),
      Style.space(650)
    )

    PanelKeyCatcher {
      id: keyCatcher
      anchors.fill: parent
      blocked: pasteInput.activeFocus || subredditField.activeFocus || (root.activeOverlay === "settings" && settingsView.hasTextFocus)

      onCloseRequested: {
        if (root.activeOverlay !== "") root.activeOverlay = ""
        else if (root.showPasteBox) root.showPasteBox = false
        else root.close()
      }
      onTabRequested: function(direction) { root.switchPanel(direction) }
      onMoveRequested: function(dx, dy) {
        if (root.activeOverlay !== "") return
        if (dx !== 0) {
          var tabs = ["my_print", "morning", "discover", "archive"]
          var cur = tabs.indexOf(root.activeTab)
          var next = (cur + dx + tabs.length) % tabs.length
          root.activeTab = tabs[next]
          if (root.activeTab === "discover" && (root.stateData.discover.stories || []).length === 0) {
            root.fetchDiscover(root.discoverTopic)
          }
        }
        if (dy !== 0 && root.activeTab === "my_print" && root.articles.length > 0) {
          root.focusedArticleIndex = Math.max(0, Math.min(root.articles.length - 1, root.focusedArticleIndex + dy))
        }
      }
      onActivateRequested: {
        if (root.activeOverlay === "" && root.activeTab === "my_print" && root.articles.length > 0) {
          var item = root.articles[Math.min(root.focusedArticleIndex, root.articles.length - 1)]
          if (item) root.openPreview(item)
        }
      }
      onTextKey: function(key) {
        if (root.activeOverlay !== "") return
        if (key === "1") root.activeTab = "my_print"
        else if (key === "2") root.activeTab = "morning"
        else if (key === "3") { root.activeTab = "discover"; if ((root.stateData.discover.stories || []).length === 0) root.fetchDiscover(root.discoverTopic) }
        else if (key === "4") root.activeTab = "archive"
        else if (key === "v" || key === "V") root.addFromClipboard()
        else if (key === "g" || key === "G") root.generate(root.activeTab === "morning" ? "morning" : "my_print")
        else if (key === "u" || key === "U") root.undoRemove()
        else if (key === "r" || key === "R") { if (root.activeTab === "discover") root.fetchDiscover(root.discoverTopic); else root.refresh() }
        else if (key === ",") root.openSettings()
        else if (key === "?") root.openGuide()
        else if (key === " " && root.activeTab === "my_print" && root.articles.length > 0) {
          var art = root.articles[Math.min(root.focusedArticleIndex, root.articles.length - 1)]
          if (art) root.toggleSelect(art.id)
        }
      }

      // Main newspaper view
      Column {
        id: mainColumn
        visible: root.activeOverlay === ""
        anchors.left: parent.left
        anchors.right: parent.right
        spacing: Style.space(10)

        // ==================== MASTHEAD ====================
        Column {
          width: parent.width
          spacing: Style.space(3)

          Text {
            width: parent.width
            horizontalAlignment: Text.AlignHCenter
            text: root.mastheadTitle
            textFormat: Text.PlainText
            elide: Text.ElideRight
            color: root.foreground
            font.family: root.mastheadFamily
            font.pixelSize: Style.space(27)
          }

          Text {
            width: parent.width
            horizontalAlignment: Text.AlignHCenter
            text: root.formattedDate()
            textFormat: Text.PlainText
            color: root.dim
            font.family: root.uiFont
            font.pixelSize: Style.font.caption
            font.letterSpacing: 0.4
          }

          Item { width: 1; height: Style.space(3) }

          // Authentic broadsheet double horizontal rule
          Rectangle { width: parent.width; height: 2; color: root.strongRule }
          Rectangle { width: parent.width; height: 1; color: root.hairline }
        }

        // ==================== TABS ====================
        Item {
          width: parent.width
          implicitHeight: Style.space(29)

          Row {
            anchors.horizontalCenter: parent.horizontalCenter
            spacing: Style.space(16)

            EditorialTab {
              label: root.totalCount > 0 ? "My Print (" + root.totalCount + ")" : "My Print"
              active: root.activeTab === "my_print"
              onClicked: root.activeTab = "my_print"
            }
            EditorialTab {
              label: "Morning Edition"
              active: root.activeTab === "morning"
              onClicked: root.activeTab = "morning"
            }
            EditorialTab {
              label: "Discover"
              active: root.activeTab === "discover"
              onClicked: {
                root.activeTab = "discover"
                if ((root.stateData.discover.stories || []).length === 0) root.fetchDiscover(root.discoverTopic)
              }
            }
            EditorialTab {
              label: root.hasUnreadEdition ? "Archive •" : "Archive"
              active: root.activeTab === "archive"
              onClicked: {
                root.activeTab = "archive"
                if (root.hasUnreadEdition) root.enqueueCli(["mark-read"])
              }
            }
          }

          Rectangle {
            anchors.left: parent.left
            anchors.right: parent.right
            anchors.bottom: parent.bottom
            height: 1
            color: root.hairline
          }
        }

        // Status / feedback strip (subtle, editorial left-border rule)
        Rectangle {
          visible: root.statusBanner !== ""
          width: parent.width
          implicitHeight: bannerText.implicitHeight + Style.space(12)
          color: root.alpha(root.statusTone === "error" ? root.urgent : root.accent, 0.10)

          Rectangle {
            anchors.left: parent.left
            anchors.top: parent.top
            anchors.bottom: parent.bottom
            width: 3
            color: root.statusTone === "error" ? root.urgent : root.accent
          }

          Text {
            id: bannerText
            anchors.left: parent.left; anchors.right: parent.right; anchors.verticalCenter: parent.verticalCenter
            anchors.leftMargin: Style.space(10); anchors.rightMargin: Style.space(8)
            text: root.statusBanner
            textFormat: Text.PlainText
            wrapMode: Text.WordWrap
            color: root.foreground
            font.family: root.uiFont
            font.pixelSize: Style.font.caption
          }
        }

        // ==================== TAB 1: MY PRINT ====================
        Column {
          visible: root.activeTab === "my_print"
          width: parent.width
          spacing: Style.space(8)

          // Section heading + summary
          Item {
            width: parent.width
            implicitHeight: headingCol.implicitHeight

            Column {
              id: headingCol
              anchors.left: parent.left
              anchors.right: batchRow.left
              anchors.rightMargin: Style.space(6)
              spacing: Style.space(2)

              Text {
                text: "YOUR NEXT EDITION"
                textFormat: Text.PlainText
                color: root.dim
                font.family: root.uiFont
                font.pixelSize: Style.font.caption
                font.letterSpacing: 1.1
                font.weight: Font.DemiBold
              }

              Text {
                text: root.totalCount === 0
                  ? "No articles collected yet"
                  : root.selectedCount + (root.selectedCount === 1 ? " article" : " articles")
                    + (root.selectedCount !== root.totalCount ? " of " + root.totalCount : "")
                    + " · " + root.totalReadingMin + " min read"
                textFormat: Text.PlainText
                color: root.foreground
                font.family: root.uiFont
                font.pixelSize: Style.font.bodySmall
              }
            }

            Row {
              id: batchRow
              anchors.right: parent.right
              anchors.verticalCenter: parent.verticalCenter
              spacing: Style.space(4)

              Button {
                visible: root.totalCount > 1
                text: root.selectedCount === root.totalCount ? "None" : "All"
                foreground: root.dim
                fontFamily: root.uiFont
                fontSize: Style.font.caption
                horizontalPadding: Style.space(5)
                verticalPadding: Style.space(2)
                onClicked: root.selectAll(root.selectedCount !== root.totalCount)
              }

              Button {
                visible: root.batchCount > 1
                text: "Part " + root.selectedBatch + "/" + root.batchCount + " ↻"
                bordered: true
                foreground: root.foreground
                fontFamily: root.uiFont
                fontSize: Style.font.caption
                horizontalPadding: Style.space(6)
                verticalPadding: Style.space(2)
                tooltipText: "API limit is 10 URLs per edition — cycle parts to print all collected articles"
                onClicked: root.selectedBatch = (root.selectedBatch % root.batchCount) + 1
              }
            }
          }

          // Undo removal bar
          Rectangle {
            visible: root.stateData.canUndoRemove === true
            width: parent.width
            implicitHeight: undoRow.implicitHeight + Style.space(8)
            color: root.alpha(root.foreground, 0.05)

            Item {
              id: undoRow
              anchors.left: parent.left; anchors.right: parent.right; anchors.verticalCenter: parent.verticalCenter
              anchors.leftMargin: Style.space(8); anchors.rightMargin: Style.space(6)
              implicitHeight: Style.space(22)

              Text {
                anchors.left: parent.left; anchors.right: undoBtn.left; anchors.rightMargin: Style.space(8); anchors.verticalCenter: parent.verticalCenter
                text: "Removed \"" + String(root.stateData.lastRemovedTitle || "article") + "\""
                textFormat: Text.PlainText
                elide: Text.ElideRight
                color: root.dim
                font.family: root.uiFont
                font.pixelSize: Style.font.caption
              }

              Button {
                id: undoBtn
                anchors.right: parent.right; anchors.verticalCenter: parent.verticalCenter
                text: "Undo"
                bordered: true
                foreground: root.foreground
                fontFamily: root.uiFont
                fontSize: Style.font.caption
                horizontalPadding: Style.space(8)
                verticalPadding: Style.space(2)
                onClicked: root.undoRemove()
              }
            }
          }

          // Empty state
          Item {
            visible: root.articles.length === 0
            width: parent.width
            implicitHeight: Style.space(128)

            Column {
              anchors.centerIn: parent
              width: parent.width - Style.space(24)
              spacing: Style.space(6)

              Text {
                width: parent.width
                horizontalAlignment: Text.AlignHCenter
                text: "Your newspaper starts here."
                textFormat: Text.PlainText
                color: root.foreground
                font.family: root.serifFamily
                font.pixelSize: Style.space(16)
                font.italic: true
              }

              Text {
                width: parent.width
                horizontalAlignment: Text.AlignHCenter
                text: "Press Alt+P on any article while browsing."
                textFormat: Text.PlainText
                color: root.dim
                font.family: root.uiFont
                font.pixelSize: Style.font.bodySmall
              }
            }
          }

          // Numbered editorial article list
          Flickable {
            visible: root.articles.length > 0
            width: parent.width
            height: Math.min(Style.space(288), articleListCol.implicitHeight)
            contentWidth: width
            contentHeight: articleListCol.implicitHeight
            clip: true
            boundsBehavior: Flickable.StopAtBounds
            interactive: contentHeight > height
            ScrollBar.vertical: ScrollBar { policy: ScrollBar.AsNeeded }

            Column {
              id: articleListCol
              width: parent.width
              spacing: 0

              Repeater {
                model: root.articles

                delegate: Item {
                  id: artRow
                  required property var modelData
                  required property int index

                  width: articleListCol.width
                  readonly property real textBlockHeight: artTitle.implicitHeight + artMeta.implicitHeight + Style.space(2)
                  implicitHeight: Math.max(textBlockHeight, Style.space(36)) + Style.space(16)
                  height: implicitHeight

                  Rectangle {
                    anchors.fill: parent
                    color: rowHover.containsMouse || root.focusedArticleIndex === artRow.index
                      ? root.alpha(root.foreground, 0.045)
                      : "transparent"
                  }

                  MouseArea {
                    id: rowHover
                    anchors.fill: parent
                    hoverEnabled: true
                    acceptedButtons: Qt.NoButton
                  }

                  Item {
                    id: artInner
                    anchors.left: parent.left
                    anchors.right: parent.right
                    anchors.top: parent.top
                    anchors.bottom: parent.bottom
                    anchors.leftMargin: Style.space(2)
                    anchors.rightMargin: Style.space(2)
                    anchors.topMargin: Style.space(6)
                    anchors.bottomMargin: Style.space(7)

                    // Selection toggle + two-digit editorial index
                    Row {
                      id: artLead
                      anchors.left: parent.left
                      anchors.verticalCenter: parent.verticalCenter
                      spacing: Style.space(6)

                      Rectangle {
                        width: Style.space(13)
                        height: Style.space(13)
                        anchors.verticalCenter: parent.verticalCenter
                        color: artRow.modelData.selected ? root.foreground : "transparent"
                        border.color: artRow.modelData.selected ? root.foreground : root.dim
                        border.width: 1

                        Text {
                          visible: artRow.modelData.selected
                          anchors.centerIn: parent
                          text: "✓"
                          color: root.surface
                          font.pixelSize: Style.space(9)
                          font.bold: true
                        }

                        MouseArea {
                          anchors.fill: parent
                          anchors.margins: -3
                          cursorShape: Qt.PointingHandCursor
                          onClicked: root.toggleSelect(artRow.modelData.id)
                        }
                      }

                      Text {
                        anchors.verticalCenter: parent.verticalCenter
                        text: root.padTwo(artRow.index + 1)
                        textFormat: Text.PlainText
                        color: artRow.modelData.selected ? root.dim : root.muted
                        font.family: root.uiFont
                        font.pixelSize: Style.font.caption
                        font.weight: Font.Medium
                      }
                    }

                    // Headline + byline meta (click to preview)
                    Item {
                      id: artCopyWrap
                      anchors.left: artLead.right
                      anchors.leftMargin: Style.space(8)
                      anchors.right: artActions.left
                      anchors.rightMargin: Style.space(6)
                      anchors.verticalCenter: parent.verticalCenter
                      height: artRow.textBlockHeight

                      Text {
                        id: artTitle
                        anchors.left: parent.left
                        anchors.right: parent.right
                        anchors.top: parent.top
                        text: String(artRow.modelData.title || "Untitled")
                        textFormat: Text.PlainText
                        elide: Text.ElideRight
                        color: artRow.modelData.selected ? root.foreground : root.muted
                        font.family: root.serifFamily
                        font.pixelSize: Style.space(13.5)
                        font.weight: Font.Medium
                      }

                      Text {
                        id: artMeta
                        anchors.left: parent.left
                        anchors.right: parent.right
                        anchors.top: artTitle.bottom
                        anchors.topMargin: Style.space(2)
                        text: {
                          var bits = [
                            String(artRow.modelData.source || "Web"),
                            (artRow.modelData.readingTimeMin || 3) + " min"
                          ]
                          if (artRow.modelData.kind === "selection") bits.push("Selection")
                          if (artRow.modelData.extractionStatus === "paywalled") bits.push("Paywall")
                          else if (artRow.modelData.extractionStatus === "failed") bits.push("Retry")
                          return bits.join(" · ")
                        }
                        textFormat: Text.PlainText
                        elide: Text.ElideRight
                        color: root.dim
                        font.family: root.uiFont
                        font.pixelSize: Style.font.caption
                      }

                      MouseArea {
                        anchors.fill: parent
                        cursorShape: Qt.PointingHandCursor
                        onClicked: {
                          root.focusedArticleIndex = artRow.index
                          root.openPreview(artRow.modelData)
                        }
                      }
                    }

                    // Compact editorial controls
                    Row {
                      id: artActions
                      anchors.right: parent.right
                      anchors.verticalCenter: parent.verticalCenter
                      spacing: Style.space(1)

                      TinyAction {
                        label: "↑"
                        tip: "Move up"
                        enabledAction: artRow.index > 0
                        onTriggered: root.reorder(artRow.modelData.id, "up")
                      }
                      TinyAction {
                        label: "↓"
                        tip: "Move down"
                        enabledAction: artRow.index < root.articles.length - 1
                        onTriggered: root.reorder(artRow.modelData.id, "down")
                      }
                      TinyAction {
                        visible: String(artRow.modelData.url || "").indexOf("http") === 0
                        label: "↗"
                        tip: "Open original article"
                        onTriggered: Qt.openUrlExternally(artRow.modelData.url)
                      }
                      TinyAction {
                        label: "×"
                        tip: "Remove article"
                        danger: true
                        onTriggered: root.removeArticle(artRow.modelData.id)
                      }
                    }
                  }

                  // Hairline rule between stories
                  Rectangle {
                    visible: artRow.index < root.articles.length - 1
                    anchors.left: parent.left
                    anchors.right: parent.right
                    anchors.bottom: parent.bottom
                    height: 1
                    color: root.hairline
                  }
                }
              }
            }
          }

          // Quick Add strip (+ Add from clipboard / + Paste URLs)
          Row {
            width: parent.width
            spacing: Style.space(8)

            Button {
              text: "+ Add from clipboard"
              foreground: root.foreground
              fontFamily: root.uiFont
              fontSize: Style.font.caption
              horizontalPadding: Style.space(6)
              verticalPadding: Style.space(4)
              onClicked: root.addFromClipboard()
            }

            Button {
              text: root.showPasteBox ? "Cancel paste" : "+ Paste URLs"
              foreground: root.dim
              fontFamily: root.uiFont
              fontSize: Style.font.caption
              horizontalPadding: Style.space(6)
              verticalPadding: Style.space(4)
              onClicked: {
                root.showPasteBox = !root.showPasteBox
                if (root.showPasteBox) Qt.callLater(function() { pasteInput.forceActiveFocus() })
              }
            }
          }

          // Expandable multi-URL paste box
          Column {
            visible: root.showPasteBox
            width: parent.width
            spacing: Style.space(6)

            TextArea {
              id: pasteInput
              width: parent.width
              height: Style.space(62)
              placeholderText: "Paste one or more article URLs (one per line)…"
              wrapMode: TextEdit.Wrap
              color: root.foreground
              font.family: root.uiFont
              font.pixelSize: Style.font.caption
              background: Rectangle {
                color: root.alpha(root.foreground, 0.05)
                border.color: pasteInput.activeFocus ? root.accent : root.hairline
                border.width: 1
              }
            }

            Row {
              width: parent.width
              spacing: Style.space(6)
              Button {
                text: "Add URL(s)"
                bordered: true
                selected: true
                foreground: root.foreground
                fontFamily: root.uiFont
                fontSize: Style.font.caption
                horizontalPadding: Style.space(10)
                verticalPadding: Style.space(4)
                onClicked: root.addPastedUrls()
              }
            }
          }

          // Primary Editorial CTA button
          Rectangle {
            id: generateMyPrintBtn
            width: parent.width
            height: Style.space(36)
            color: root.generating || root.selectedUrlCount === 0
              ? root.alpha(root.foreground, 0.25)
              : (genMyHover.containsMouse ? root.alpha(root.foreground, 0.88) : root.foreground)

            Text {
              anchors.centerIn: parent
              text: root.generating
                ? "Typesetting your broadsheet…"
                : (root.batchCount > 1
                  ? "Generate My Newspaper (Part " + root.selectedBatch + " of " + root.batchCount + ")"
                  : "Generate My Newspaper")
              textFormat: Text.PlainText
              color: root.surface
              font.family: root.uiFont
              font.pixelSize: Style.font.bodySmall
              font.weight: Font.DemiBold
              font.letterSpacing: 0.3
            }

            MouseArea {
              id: genMyHover
              anchors.fill: parent
              hoverEnabled: true
              cursorShape: root.generating || root.selectedUrlCount === 0 ? Qt.ArrowCursor : Qt.PointingHandCursor
              onClicked: if (!root.generating && root.selectedUrlCount > 0) root.generate("my_print")
            }
          }

          Text {
            width: parent.width
            text: "Generation sends selected URLs to your configured service."
            textFormat: Text.PlainText
            wrapMode: Text.WordWrap
            horizontalAlignment: Text.AlignHCenter
            color: root.muted
            font.family: root.uiFont
            font.pixelSize: Style.space(10.5)
          }
        }

        // ==================== TAB 2: MORNING EDITION ====================
        Column {
          visible: root.activeTab === "morning"
          width: parent.width
          spacing: Style.space(10)

          Text {
            width: parent.width
            text: "MORNING EDITION"
            textFormat: Text.PlainText
            color: root.dim
            font.family: root.uiFont
            font.pixelSize: Style.font.caption
            font.letterSpacing: 1.1
            font.weight: Font.DemiBold
          }

          Text {
            width: parent.width
            wrapMode: Text.WordWrap
            textFormat: Text.PlainText
            color: root.foreground
            font.family: root.uiFont
            font.pixelSize: Style.font.bodySmall
            lineHeight: 1.4
            text: root.selectedUrlCount > 0
              ? "Combines your " + root.selectedUrlCount + " collected " + (root.selectedUrlCount === 1 ? "article" : "articles") + " first, then fills up to " + Number(root.prefs.maxStories || 6) + " stories from today's headlines."
              : "Generates today's fresh broadsheet (" + Number(root.prefs.maxStories || 6) + " stories, target " + Number(root.prefs.targetPages || 6) + " pages) from your chosen topics."
          }

          Text {
            text: "PREFERRED TOPICS"
            textFormat: Text.PlainText
            color: root.dim
            font.family: root.uiFont
            font.pixelSize: Style.font.caption
            font.letterSpacing: 1.0
          }

          Flow {
            width: parent.width
            spacing: Style.space(5)
            Repeater {
              model: ["AI", "Hacker News", "Tech", "Politics", "Economy", "Pop culture", "हिन्दी"]
              delegate: Button {
                required property string modelData
                text: modelData
                bordered: true
                selected: root.preferredTopicsList.indexOf(modelData) >= 0
                foreground: root.foreground
                fontFamily: root.uiFont
                fontSize: Style.font.caption
                horizontalPadding: Style.space(8)
                verticalPadding: Style.space(3)
                onClicked: root.togglePreferredTopic(modelData)
              }
            }
          }

          Rectangle { width: parent.width; height: 1; color: root.hairline }

          // Print spec & back-pages summary
          Text {
            width: parent.width
            wrapMode: Text.WordWrap
            textFormat: Text.PlainText
            color: root.dim
            font.family: root.uiFont
            font.pixelSize: Style.font.caption
            lineHeight: 1.45
            text: {
              var extras = []
              if (root.prefs.includeCrossword !== false) extras.push("Crossword (" + String(root.prefs.crosswordDifficulty || "medium") + ")")
              if (root.prefs.includeComic !== false) extras.push("xkcd")
              if (root.prefs.includeWatch !== false) extras.push("Moctale")
              if (root.prefs.includeSher === true) extras.push("Rekhta")
              var spec = String(root.prefs.size || "A4") + " · "
                + String(root.prefs.printStyle || "classic") + " · "
                + (root.prefs.color ? "Color" : "Monochrome") + " · "
                + Number(root.prefs.targetPages || 6) + " target pages"
              var sched = root.prefs.autoDelivery
                ? "Automatic delivery enabled daily at " + String(root.prefs.deliveryTime || "08:00")
                : "Automatic morning delivery is off (enable in Settings)"
              return spec + "\nBack pages: " + (extras.length > 0 ? extras.join(", ") : "None") + "\n" + sched
            }
          }

          Rectangle {
            width: parent.width
            height: Style.space(36)
            color: root.generating
              ? root.alpha(root.foreground, 0.25)
              : (genMorningHover.containsMouse ? root.alpha(root.foreground, 0.88) : root.foreground)

            Text {
              anchors.centerIn: parent
              text: root.generating ? "Typesetting Morning Edition…" : "Generate Morning Edition"
              textFormat: Text.PlainText
              color: root.surface
              font.family: root.uiFont
              font.pixelSize: Style.font.bodySmall
              font.weight: Font.DemiBold
            }

            MouseArea {
              id: genMorningHover
              anchors.fill: parent
              hoverEnabled: true
              cursorShape: root.generating ? Qt.ArrowCursor : Qt.PointingHandCursor
              onClicked: if (!root.generating) root.generate("morning")
            }
          }
        }

        // ==================== TAB 3: DISCOVER ====================
        Column {
          visible: root.activeTab === "discover"
          width: parent.width
          spacing: Style.space(8)

          Flow {
            width: parent.width
            spacing: Style.space(4)
            Repeater {
              model: root.discoverTopics
              delegate: Button {
                required property string modelData
                text: modelData
                bordered: true
                selected: root.discoverTopic === modelData
                foreground: root.foreground
                fontFamily: root.uiFont
                fontSize: Style.font.caption
                horizontalPadding: Style.space(7)
                verticalPadding: Style.space(2)
                onClicked: root.fetchDiscover(modelData)
              }
            }
          }

          // Custom subreddit filter when Reddit topic is active
          Row {
            visible: root.discoverTopic === "Reddit"
            width: parent.width
            spacing: Style.space(6)
            TextField {
              id: subredditField
              width: parent.width - subGoBtn.width - Style.space(6)
              placeholderText: "Subreddits (e.g. LocalLLaMA, programming)"
              text: root.customSubredditInput
              onTextChanged: root.customSubredditInput = text
              onAccepted: root.fetchDiscover("Reddit")
            }
            Button {
              id: subGoBtn
              text: "Fetch"
              bordered: true
              foreground: root.foreground
              fontFamily: root.uiFont
              fontSize: Style.font.caption
              onClicked: root.fetchDiscover("Reddit")
            }
          }

          Item {
            width: parent.width
            implicitHeight: Style.space(18)
            Text {
              anchors.left: parent.left; anchors.verticalCenter: parent.verticalCenter
              text: root.discovering
                ? "Fetching live headlines…"
                : ((root.stateData.discover.stories || []).length + " headlines · " + root.discoverTopic)
              textFormat: Text.PlainText
              color: root.dim
              font.family: root.uiFont
              font.pixelSize: Style.font.caption
            }
            Button {
              anchors.right: parent.right; anchors.verticalCenter: parent.verticalCenter
              text: "Refresh"
              enabled: !root.discovering
              foreground: root.dim
              fontFamily: root.uiFont
              fontSize: Style.font.caption
              horizontalPadding: Style.space(5)
              verticalPadding: Style.space(1)
              onClicked: root.fetchDiscover(root.discoverTopic)
            }
          }

          Flickable {
            width: parent.width
            height: Math.min(Style.space(310), Math.max(Style.space(110), discoverCol.implicitHeight))
            contentWidth: width
            contentHeight: discoverCol.implicitHeight
            clip: true
            boundsBehavior: Flickable.StopAtBounds
            interactive: contentHeight > height
            ScrollBar.vertical: ScrollBar { policy: ScrollBar.AsNeeded }

            Column {
              id: discoverCol
              width: parent.width
              spacing: 0

              Text {
                visible: !root.discovering && (root.stateData.discover.stories || []).length === 0
                width: parent.width
                topPadding: Style.space(28)
                horizontalAlignment: Text.AlignHCenter
                text: root.stateData.discover.error ? "Could not load headlines: " + root.stateData.discover.error : "Select a topic to browse today's headlines."
                wrapMode: Text.WordWrap
                color: root.dim
                font.family: root.uiFont
                font.pixelSize: Style.font.bodySmall
              }

              Repeater {
                model: root.stateData.discover.stories || []
                delegate: Item {
                  id: dRow
                  required property var modelData
                  required property int index
                  readonly property bool alreadyAdded: root.isUrlCollected(modelData.url)

                  width: discoverCol.width
                  implicitHeight: dInner.height + Style.space(16)
                  height: implicitHeight

                  Item {
                    id: dInner
                    anchors.left: parent.left; anchors.right: parent.right; anchors.verticalCenter: parent.verticalCenter
                    height: Math.max(dCopy.implicitHeight, dBtn.implicitHeight, Style.space(34))

                    Item {
                      id: dCopyWrap
                      anchors.left: parent.left
                      anchors.right: dBtn.left
                      anchors.rightMargin: Style.space(8)
                      anchors.top: parent.top
                      anchors.bottom: parent.bottom

                      Column {
                        id: dCopy
                        anchors.left: parent.left
                        anchors.right: parent.right
                        anchors.verticalCenter: parent.verticalCenter
                        spacing: Style.space(2)

                        Text {
                          width: parent.width
                          text: String(dRow.modelData.title || "")
                          textFormat: Text.PlainText
                          wrapMode: Text.WordWrap
                          maximumLineCount: 2
                          elide: Text.ElideRight
                          color: root.foreground
                          font.family: root.serifFamily
                          font.pixelSize: Style.space(13)
                          font.weight: Font.Medium
                        }

                        Text {
                          width: parent.width
                          text: String(dRow.modelData.source || "") + (dRow.modelData.topic ? " · " + dRow.modelData.topic : "")
                          textFormat: Text.PlainText
                          elide: Text.ElideRight
                          color: root.dim
                          font.family: root.uiFont
                          font.pixelSize: Style.font.caption
                        }
                      }

                      MouseArea {
                        anchors.fill: parent
                        cursorShape: Qt.PointingHandCursor
                        onClicked: Qt.openUrlExternally(dRow.modelData.url)
                      }
                    }

                    Button {
                      id: dBtn
                      anchors.right: parent.right
                      anchors.verticalCenter: parent.verticalCenter
                      text: dRow.alreadyAdded ? "In Print ✓" : "+ Print"
                      bordered: true
                      selected: dRow.alreadyAdded
                      foreground: root.foreground
                      fontFamily: root.uiFont
                      fontSize: Style.font.caption
                      horizontalPadding: Style.space(8)
                      verticalPadding: Style.space(3)
                      onClicked: root.addDiscoverStory(dRow.modelData)
                    }
                  }

                  Rectangle {
                    visible: dRow.index < (root.stateData.discover.stories || []).length - 1
                    anchors.left: parent.left; anchors.right: parent.right; anchors.bottom: parent.bottom
                    height: 1
                    color: root.hairline
                  }
                }
              }
            }
          }
        }

        // ==================== TAB 4: ARCHIVE ====================
        Column {
          visible: root.activeTab === "archive"
          width: parent.width
          spacing: Style.space(8)

          Text {
            text: "EDITION ARCHIVE"
            textFormat: Text.PlainText
            color: root.dim
            font.family: root.uiFont
            font.pixelSize: Style.font.caption
            font.letterSpacing: 1.1
            font.weight: Font.DemiBold
          }

          Item {
            visible: root.editions.length === 0
            width: parent.width
            implicitHeight: Style.space(120)
            Text {
              anchors.centerIn: parent
              width: parent.width - Style.space(20)
              horizontalAlignment: Text.AlignHCenter
              wrapMode: Text.WordWrap
              text: "No newspapers generated yet.\nYour printed editions will be archived here."
              color: root.dim
              font.family: root.serifFamily
              font.pixelSize: Style.space(14)
              font.italic: true
            }
          }

          Flickable {
            visible: root.editions.length > 0
            width: parent.width
            height: Math.min(Style.space(330), archiveCol.implicitHeight)
            contentWidth: width
            contentHeight: archiveCol.implicitHeight
            clip: true
            boundsBehavior: Flickable.StopAtBounds
            interactive: contentHeight > height
            ScrollBar.vertical: ScrollBar { policy: ScrollBar.AsNeeded }

            Column {
              id: archiveCol
              width: parent.width
              spacing: 0

              Repeater {
                model: root.editions
                delegate: Item {
                  id: edRow
                  required property var modelData
                  required property int index
                  readonly property bool expanded: root.expandedEditionId === edRow.modelData.id

                  width: archiveCol.width
                  implicitHeight: edCol.implicitHeight + Style.space(14)

                  Column {
                    id: edCol
                    anchors.left: parent.left; anchors.right: parent.right; anchors.verticalCenter: parent.verticalCenter
                    spacing: Style.space(5)

                    Item {
                      width: parent.width
                      height: Math.max(edHead.implicitHeight, edActions.implicitHeight, Style.space(36))

                      Item {
                        id: edHeadWrap
                        anchors.left: parent.left
                        anchors.right: edActions.left
                        anchors.rightMargin: Style.space(6)
                        anchors.top: parent.top
                        anchors.bottom: parent.bottom

                        Column {
                          id: edHead
                          anchors.left: parent.left
                          anchors.right: parent.right
                          anchors.verticalCenter: parent.verticalCenter
                          spacing: Style.space(2)

                          Text {
                            width: parent.width
                            text: String(edRow.modelData.title || "The Internet Print")
                            textFormat: Text.PlainText
                            elide: Text.ElideRight
                            color: root.foreground
                            font.family: root.serifFamily
                            font.pixelSize: Style.space(14)
                            font.weight: Font.DemiBold
                          }

                          Text {
                            width: parent.width
                            text: {
                              var pages = edRow.modelData.actualPages > 0
                                ? edRow.modelData.actualPages + " pages"
                                : (edRow.modelData.estimatedPages > 0 ? "~" + edRow.modelData.estimatedPages + " pages (est.)" : "")
                              var parts = [
                                root.formatEditionDate(edRow.modelData.generatedAt),
                                edRow.modelData.storyCount + (edRow.modelData.storyCount === 1 ? " story" : " stories")
                              ]
                              if (pages !== "") parts.push(pages)
                              if (edRow.modelData.localHtmlPath) parts.push("Offline copy")
                              return parts.join(" · ")
                            }
                            textFormat: Text.PlainText
                            elide: Text.ElideRight
                            color: root.dim
                            font.family: root.uiFont
                            font.pixelSize: Style.font.caption
                          }
                        }

                        MouseArea {
                          anchors.fill: parent
                          cursorShape: Qt.PointingHandCursor
                          onClicked: root.expandedEditionId = edRow.expanded ? -1 : edRow.modelData.id
                        }
                      }

                      Row {
                        id: edActions
                        anchors.right: parent.right
                        anchors.verticalCenter: parent.verticalCenter
                        spacing: Style.space(4)

                        Button {
                          text: "Open"
                          bordered: true
                          foreground: root.foreground
                          fontFamily: root.uiFont
                          fontSize: Style.font.caption
                          horizontalPadding: Style.space(8)
                          verticalPadding: Style.space(2)
                          onClicked: root.openEdition(edRow.modelData)
                        }

                        TinyAction {
                          label: "⎘"
                          tip: "Copy edition link"
                          onTriggered: root.copyLink(edRow.modelData.editionUrl)
                        }

                        TinyAction {
                          label: "×"
                          tip: "Delete from archive"
                          danger: true
                          onTriggered: root.deleteEdition(edRow.modelData)
                        }
                      }
                    }

                    // Expanded story list
                    Column {
                      visible: edRow.expanded
                      width: parent.width
                      leftPadding: Style.space(8)
                      spacing: Style.space(3)

                      Repeater {
                        model: edRow.modelData.articles || []
                        delegate: Text {
                          required property var modelData
                          required property int index
                          width: edCol.width - Style.space(12)
                          text: root.padTwo(index + 1) + "  " + String(modelData.title || "") + " — " + String(modelData.source || "")
                          textFormat: Text.PlainText
                          elide: Text.ElideRight
                          color: root.dim
                          font.family: root.uiFont
                          font.pixelSize: Style.font.caption
                        }
                      }
                    }
                  }

                  Rectangle {
                    visible: edRow.index < root.editions.length - 1
                    anchors.left: parent.left; anchors.right: parent.right; anchors.bottom: parent.bottom
                    height: 1
                    color: root.hairline
                  }
                }
              }
            }
          }
        }

        // ==================== FOOTER ====================
        Column {
          width: parent.width
          spacing: Style.space(6)

          Rectangle { width: parent.width; height: 1; color: root.hairline }

          Item {
            width: parent.width
            implicitHeight: Style.space(24)

            Button {
              anchors.left: parent.left
              anchors.verticalCenter: parent.verticalCenter
              text: "Open website ↗"
              foreground: root.dim
              fontFamily: root.uiFont
              fontSize: Style.font.caption
              horizontalPadding: Style.space(4)
              verticalPadding: Style.space(2)
              onClicked: Qt.openUrlExternally(String(root.stateData.siteUrl || "https://theinternetprint.site"))
            }

            Row {
              anchors.right: parent.right
              anchors.verticalCenter: parent.verticalCenter
              spacing: Style.space(8)

              Button {
                text: "Keybinds"
                foreground: root.dim
                fontFamily: root.uiFont
                fontSize: Style.font.caption
                horizontalPadding: Style.space(4)
                verticalPadding: Style.space(2)
                onClicked: root.openGuide()
              }

              Button {
                text: "Settings"
                foreground: root.dim
                fontFamily: root.uiFont
                fontSize: Style.font.caption
                horizontalPadding: Style.space(4)
                verticalPadding: Style.space(2)
                onClicked: root.openSettings()
              }
            }
          }
        }
      }

      // Article Preview Overlay
      ArticlePreview {
        visible: root.activeOverlay === "preview"
        anchors.fill: parent
        article: root.previewArticle
        foreground: root.foreground
        background: root.surface
        accent: root.accent
        uiFont: root.uiFont
        serifFamily: root.serifFamily
        retrying: root.retryingImport
        onBackRequested: root.activeOverlay = ""
        onOpenOriginalRequested: function(url) { Qt.openUrlExternally(url) }
        onRetryImportRequested: function(aid) { root.retryImport(aid) }
        onRemoveRequested: function(aid) { root.removeArticle(aid); root.activeOverlay = "" }
      }

      // Native Settings Overlay
      SettingsView {
        id: settingsView
        visible: root.activeOverlay === "settings"
        anchors.fill: parent
        settings: root.prefs
        foreground: root.foreground
        background: root.surface
        accent: root.accent
        uiFont: root.uiFont
        serifFamily: root.serifFamily
        onBackRequested: root.activeOverlay = ""
        onSaveRequested: function(patch) { root.saveSettingsPatch(patch, true) }
      }

      // First-run Reader's Guide & Keybinds Modal
      OnboardingModal {
        visible: root.activeOverlay === "onboarding"
        anchors.fill: parent
        foreground: root.foreground
        background: root.surface
        accent: root.accent
        uiFont: root.uiFont
        mastheadFamily: root.mastheadFamily
        serifFamily: root.serifFamily
        shortcutsInstalled: root.shortcutsInstalled
        installingShortcuts: root.installingShortcuts
        warning: root.shortcutWarning
        isFirstRun: !root.onboardingComplete
        onInstallShortcutsRequested: root.installShortcutsFromModal()
        onFinishRequested: root.completeOnboarding()
      }
    }
  }
}
