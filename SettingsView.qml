import QtQuick
import QtQuick.Controls
import qs.Commons
import qs.Commons as Commons
import qs.Ui

Item {
  id: root

  property string saveError: ""
  property var settings: ({})
  property color foreground: Commons.Color.foreground
  property color background: Commons.Color.popups.background
  property color accent: Commons.Color.accent
  property string uiFont: Style.font.family
  property string serifFamily: "Georgia"

  signal backRequested()
  signal saveRequested(var patch)

  function alpha(c, a) { return Qt.rgba(c.r, c.g, c.b, a) }
  readonly property color dim: alpha(foreground, 0.62)
  readonly property color ruleColor: alpha(foreground, 0.16)

  readonly property var builtInTopics: ["AI", "Hacker News", "Tech", "Politics", "Economy", "Pop culture", "हिन्दी"]
  property var draftTopics: []
  property string draftMode: "my_print"
  property string draftLang: "en"
  property string draftSize: "A4"
  property string draftPrintStyle: "classic"
  property string draftCrosswordDiff: "medium"
  property int draftPages: 6
  property int draftMaxStories: 6
  property bool draftColor: false
  property bool draftSectionBreaks: true
  property bool draftCrossword: true
  property bool draftComic: true
  property bool draftWatch: true
  property bool draftSher: false
  property bool draftAutoDelivery: false
  property bool draftNotifications: true
  property bool draftShowBarCount: true
  property bool draftArchiveAfterGen: false

  function loadFromSettings(s) {
    var src = s || {}
    saveError = src.timerSyncPending ? "Delivery is paused. Check the schedule and save to retry." : ""
    mastheadField.text = String(src.mastheadName || "The Internet Print")
    deliveryTimeField.text = String(src.deliveryTime || "08:00")
    customTopicsField.text = Array.isArray(src.customTopics) ? src.customTopics.join(", ") : ""
    customSubsField.text = Array.isArray(src.customSubreddits) ? src.customSubreddits.join(", ") : ""
    retentionField.text = String(src.archiveRetentionDays || 90)
    endpointField.text = String(src.endpoint || "https://theinternetprint.site/api/mcp")

    draftTopics = Array.isArray(src.preferredTopics) ? src.preferredTopics.slice() : ["AI", "Hacker News", "Tech"]
    draftMode = String(src.defaultMode || "my_print")
    draftLang = String(src.lang || "en")
    draftSize = String(src.size || "A4")
    draftPrintStyle = String(src.printStyle || "classic")
    draftCrosswordDiff = String(src.crosswordDifficulty || "medium")
    draftPages = Number(src.targetPages || 6)
    draftMaxStories = Number(src.maxStories || 6)
    draftColor = Boolean(src.color)
    draftSectionBreaks = src.sectionBreaks !== false
    draftCrossword = src.includeCrossword !== false
    draftComic = src.includeComic !== false
    draftWatch = src.includeWatch !== false
    draftSher = Boolean(src.includeSher)
    draftAutoDelivery = Boolean(src.autoDelivery)
    draftNotifications = src.desktopNotifications !== false
    draftShowBarCount = src.showBarCount !== false
    draftArchiveAfterGen = Boolean(src.archiveAfterGenerate)
  }

  function hasTopic(t) {
    return draftTopics.indexOf(t) >= 0
  }

  function toggleTopic(t) {
    var next = draftTopics.slice()
    var idx = next.indexOf(t)
    if (idx >= 0) next.splice(idx, 1)
    else next.push(t)
    draftTopics = next
  }

  function parseCsv(text) {
    var parts = String(text || "").split(",")
    var out = []
    for (var i = 0; i < parts.length; i++) {
      var item = parts[i].trim()
      if (item !== "") out.push(item)
    }
    return out
  }

  function commitSave() {
    var retention = parseInt(retentionField.text, 10)
    if (!isFinite(retention) || retention < 1) retention = 90
    root.saveRequested({
      mastheadName: mastheadField.text.trim() || "The Internet Print",
      preferredTopics: draftTopics,
      customTopics: parseCsv(customTopicsField.text),
      customSubreddits: parseCsv(customSubsField.text),
      defaultMode: draftMode,
      autoDelivery: draftAutoDelivery,
      deliveryTime: deliveryTimeField.text.trim() || "08:00",
      targetPages: draftPages,
      maxStories: draftMaxStories,
      lang: draftLang,
      size: draftSize,
      color: draftColor,
      printStyle: draftPrintStyle,
      sectionBreaks: draftSectionBreaks,
      includeCrossword: draftCrossword,
      crosswordDifficulty: draftCrosswordDiff,
      includeComic: draftComic,
      includeWatch: draftWatch,
      includeSher: draftSher,
      desktopNotifications: draftNotifications,
      showBarCount: draftShowBarCount,
      archiveAfterGenerate: draftArchiveAfterGen,
      archiveRetentionDays: retention,
      endpoint: endpointField.text.trim() || "https://theinternetprint.site/api/mcp"
    })
  }

  readonly property bool hasTextFocus: mastheadField.activeFocus || deliveryTimeField.activeFocus
    || customTopicsField.activeFocus || customSubsField.activeFocus
    || retentionField.activeFocus || endpointField.activeFocus

  component SectionLabel: Text {
    textFormat: Text.PlainText
    color: root.dim
    font.family: root.uiFont
    font.pixelSize: Style.font.caption
    font.letterSpacing: 1.1
    font.weight: Font.DemiBold
  }

  component ChoiceChip: Button {
    property bool activeChoice: false
    bordered: true
    selected: activeChoice
    foreground: root.foreground
    fontFamily: root.uiFont
    fontSize: Style.font.caption
    horizontalPadding: Style.space(8)
    verticalPadding: Style.space(3)
  }

  component ToggleRow: Item {
    id: tr
    property string label: ""
    property string sublabel: ""
    property bool checked: false
    signal toggled(bool next)

    width: parent.width
    implicitHeight: Math.max(trCopy.implicitHeight, trBtn.implicitHeight) + Style.space(4)

    Column {
      id: trCopy
      anchors.left: parent.left
      anchors.right: trBtn.left
      anchors.rightMargin: Style.space(8)
      anchors.verticalCenter: parent.verticalCenter
      spacing: Style.space(2)
      Text {
        width: parent.width
        text: tr.label
        textFormat: Text.PlainText
        elide: Text.ElideRight
        color: root.foreground
        font.family: root.uiFont
        font.pixelSize: Style.font.bodySmall
      }
      Text {
        visible: tr.sublabel !== ""
        width: parent.width
        text: tr.sublabel
        textFormat: Text.PlainText
        wrapMode: Text.WordWrap
        color: root.dim
        font.family: root.uiFont
        font.pixelSize: Style.font.caption
      }
    }

    Button {
      id: trBtn
      anchors.right: parent.right
      anchors.verticalCenter: parent.verticalCenter
      text: tr.checked ? "On" : "Off"
      bordered: true
      selected: tr.checked
      foreground: root.foreground
      fontFamily: root.uiFont
      fontSize: Style.font.caption
      horizontalPadding: Style.space(10)
      verticalPadding: Style.space(2)
      onClicked: tr.toggled(!tr.checked)
    }
  }

  Column {
    anchors.fill: parent
    spacing: Style.space(8)

    Item {
      width: parent.width
      implicitHeight: Style.space(28)

      Button {
        anchors.left: parent.left
        anchors.verticalCenter: parent.verticalCenter
        text: "← Back"
        foreground: root.foreground
        fontFamily: root.uiFont
        fontSize: Style.font.caption
        horizontalPadding: Style.space(6)
        verticalPadding: Style.space(3)
        onClicked: root.backRequested()
      }

      Text {
        anchors.centerIn: parent
        text: "PREFERENCES"
        textFormat: Text.PlainText
        color: root.foreground
        font.family: root.uiFont
        font.pixelSize: Style.font.caption
        font.letterSpacing: 1.2
        font.weight: Font.DemiBold
      }

      Button {
        anchors.right: parent.right
        anchors.verticalCenter: parent.verticalCenter
        text: "Save"
        bordered: true
        selected: true
        foreground: root.foreground
        fontFamily: root.uiFont
        fontSize: Style.font.caption
        horizontalPadding: Style.space(10)
        verticalPadding: Style.space(3)
        onClicked: root.commitSave()
      }
    }

    Rectangle { width: parent.width; height: 1; color: root.ruleColor }

    Text {
      visible: root.saveError !== ""
      width: parent.width
      text: root.saveError
      textFormat: Text.PlainText
      wrapMode: Text.WrapAnywhere
      color: root.foreground
      font.family: root.uiFont
      font.pixelSize: Style.font.caption
    }

    Flickable {
      width: parent.width
      height: Math.max(Style.space(260), parent.height - y)
      contentWidth: width
      contentHeight: formCol.implicitHeight
      clip: true
      boundsBehavior: Flickable.StopAtBounds
      ScrollBar.vertical: ScrollBar { policy: ScrollBar.AsNeeded }

      Column {
        id: formCol
        width: parent.width
        spacing: Style.space(10)

        SectionLabel { text: "NEWSPAPER IDENTITY" }

        Column {
          width: parent.width
          spacing: Style.space(4)
          Text { text: "Masthead title"; color: root.dim; font.family: root.uiFont; font.pixelSize: Style.font.caption }
          TextField { id: mastheadField; width: parent.width; placeholderText: "The Internet Print" }
        }

        Row {
          width: parent.width
          spacing: Style.space(6)
          Text { anchors.verticalCenter: parent.verticalCenter; text: "Default mode:"; color: root.dim; font.family: root.uiFont; font.pixelSize: Style.font.caption }
          ChoiceChip { text: "My Print"; activeChoice: root.draftMode === "my_print"; onClicked: root.draftMode = "my_print" }
          ChoiceChip { text: "Morning Edition"; activeChoice: root.draftMode === "morning"; onClicked: root.draftMode = "morning" }
        }

        Row {
          width: parent.width
          spacing: Style.space(6)
          Text { anchors.verticalCenter: parent.verticalCenter; text: "Language:"; color: root.dim; font.family: root.uiFont; font.pixelSize: Style.font.caption }
          ChoiceChip { text: "English"; activeChoice: root.draftLang === "en"; onClicked: root.draftLang = "en" }
          ChoiceChip { text: "हिन्दी (Hindi)"; activeChoice: root.draftLang === "hi"; onClicked: root.draftLang = "hi" }
        }

        Rectangle { width: parent.width; height: 1; color: root.ruleColor }
        SectionLabel { text: "PAPER & LAYOUT" }

        Row {
          width: parent.width
          spacing: Style.space(6)
          Text { anchors.verticalCenter: parent.verticalCenter; text: "Paper:"; color: root.dim; font.family: root.uiFont; font.pixelSize: Style.font.caption }
          ChoiceChip { text: "A4"; activeChoice: root.draftSize === "A4"; onClicked: root.draftSize = "A4" }
          ChoiceChip { text: "Letter"; activeChoice: root.draftSize === "Letter"; onClicked: root.draftSize = "Letter" }
          Item { width: Style.space(8); height: 1 }
          ChoiceChip { text: "Monochrome"; activeChoice: !root.draftColor; onClicked: root.draftColor = false }
          ChoiceChip { text: "Color"; activeChoice: root.draftColor; onClicked: root.draftColor = true }
        }

        Row {
          width: parent.width
          spacing: Style.space(6)
          Text { anchors.verticalCenter: parent.verticalCenter; text: "Style:"; color: root.dim; font.family: root.uiFont; font.pixelSize: Style.font.caption }
          ChoiceChip { text: "Classic"; activeChoice: root.draftPrintStyle === "classic"; onClicked: root.draftPrintStyle = "classic" }
          ChoiceChip { text: "Tabloid"; activeChoice: root.draftPrintStyle === "tabloid"; onClicked: root.draftPrintStyle = "tabloid" }
          ChoiceChip { text: "Sunday"; activeChoice: root.draftPrintStyle === "sunday"; onClicked: root.draftPrintStyle = "sunday" }
        }

        Row {
          width: parent.width
          spacing: Style.space(10)
          Text { anchors.verticalCenter: parent.verticalCenter; text: "Target pages: " + root.draftPages; color: root.foreground; font.family: root.uiFont; font.pixelSize: Style.font.bodySmall }
          ChoiceChip { text: "−"; onClicked: root.draftPages = Math.max(2, root.draftPages - 1) }
          ChoiceChip { text: "+"; onClicked: root.draftPages = Math.min(12, root.draftPages + 1) }
          Item { width: Style.space(6); height: 1 }
          Text { anchors.verticalCenter: parent.verticalCenter; text: "Max stories: " + root.draftMaxStories; color: root.foreground; font.family: root.uiFont; font.pixelSize: Style.font.bodySmall }
          ChoiceChip { text: "−"; onClicked: root.draftMaxStories = Math.max(1, root.draftMaxStories - 1) }
          ChoiceChip { text: "+"; onClicked: root.draftMaxStories = Math.min(10, root.draftMaxStories + 1) }
        }

        ToggleRow {
          label: "Dedicated back-page section breaks"
          checked: root.draftSectionBreaks
          onToggled: function(v) { root.draftSectionBreaks = v }
        }

        Rectangle { width: parent.width; height: 1; color: root.ruleColor }
        SectionLabel { text: "BACK PAGES & EXTRAS" }

        ToggleRow {
          label: "Daily Crossword"
          checked: root.draftCrossword
          onToggled: function(v) { root.draftCrossword = v }
        }

        Row {
          visible: root.draftCrossword
          width: parent.width
          spacing: Style.space(6)
          Text { anchors.verticalCenter: parent.verticalCenter; text: "Difficulty:"; color: root.dim; font.family: root.uiFont; font.pixelSize: Style.font.caption }
          ChoiceChip { text: "Easy"; activeChoice: root.draftCrosswordDiff === "easy"; onClicked: root.draftCrosswordDiff = "easy" }
          ChoiceChip { text: "Medium"; activeChoice: root.draftCrosswordDiff === "medium"; onClicked: root.draftCrosswordDiff = "medium" }
          ChoiceChip { text: "Hard"; activeChoice: root.draftCrosswordDiff === "hard"; onClicked: root.draftCrosswordDiff = "hard" }
        }

        ToggleRow {
          label: "xkcd comic strip"
          checked: root.draftComic
          onToggled: function(v) { root.draftComic = v }
        }

        ToggleRow {
          label: "Moctale watch recommendations"
          checked: root.draftWatch
          onToggled: function(v) { root.draftWatch = v }
        }

        ToggleRow {
          label: "Rekhta poetry couplet (Sher)"
          checked: root.draftSher
          onToggled: function(v) { root.draftSher = v }
        }

        Rectangle { width: parent.width; height: 1; color: root.ruleColor }
        SectionLabel { text: "MORNING TOPICS & SUBREDDITS" }

        Flow {
          width: parent.width
          spacing: Style.space(5)
          Repeater {
            model: root.builtInTopics
            delegate: ChoiceChip {
              required property string modelData
              text: modelData
              activeChoice: root.hasTopic(modelData)
              onClicked: root.toggleTopic(modelData)
            }
          }
        }

        Column {
          width: parent.width
          spacing: Style.space(4)
          Text { text: "Custom topics (comma-separated)"; color: root.dim; font.family: root.uiFont; font.pixelSize: Style.font.caption }
          TextField { id: customTopicsField; width: parent.width; placeholderText: "e.g. Science, Design" }
        }

        Column {
          width: parent.width
          spacing: Style.space(4)
          Text { text: "Custom subreddits (comma-separated)"; color: root.dim; font.family: root.uiFont; font.pixelSize: Style.font.caption }
          TextField { id: customSubsField; width: parent.width; placeholderText: "e.g. LocalLLaMA, programming, linux" }
        }

        Rectangle { width: parent.width; height: 1; color: root.ruleColor }
        SectionLabel { text: "AUTOMATIC MORNING DELIVERY" }

        ToggleRow {
          label: "Daily scheduled delivery"
          sublabel: "Uses a persistent systemd user timer; runs on next login if machine was off."
          checked: root.draftAutoDelivery
          onToggled: function(v) { root.draftAutoDelivery = v }
        }

        Row {
          width: parent.width
          spacing: Style.space(8)
          Text { anchors.verticalCenter: parent.verticalCenter; text: "Delivery time (24h HH:MM):"; color: root.dim; font.family: root.uiFont; font.pixelSize: Style.font.caption }
          TextField { id: deliveryTimeField; width: Style.space(86); placeholderText: "08:00" }
        }

        ToggleRow {
          label: "Archive included articles after generating"
          sublabel: "Only verified-included articles are archived; failed imports always stay."
          checked: root.draftArchiveAfterGen
          onToggled: function(v) { root.draftArchiveAfterGen = v }
        }

        Rectangle { width: parent.width; height: 1; color: root.ruleColor }
        SectionLabel { text: "DESKTOP, ARCHIVE & ENDPOINT" }

        ToggleRow {
          label: "Show collected count in bar"
          checked: root.draftShowBarCount
          onToggled: function(v) { root.draftShowBarCount = v }
        }

        ToggleRow {
          label: "Desktop notifications"
          checked: root.draftNotifications
          onToggled: function(v) { root.draftNotifications = v }
        }

        Row {
          width: parent.width
          spacing: Style.space(8)
          Text { anchors.verticalCenter: parent.verticalCenter; text: "Archive retention (days):"; color: root.dim; font.family: root.uiFont; font.pixelSize: Style.font.caption }
          TextField { id: retentionField; width: Style.space(76); placeholderText: "90"; inputMethodHints: Qt.ImhDigitsOnly }
        }

        Column {
          width: parent.width
          spacing: Style.space(4)
          Text { text: "The Internet Print MCP endpoint"; color: root.dim; font.family: root.uiFont; font.pixelSize: Style.font.caption }
          TextField { id: endpointField; width: parent.width; placeholderText: "https://theinternetprint.site/api/mcp" }
        }

        Rectangle { width: parent.width; height: 1; color: root.ruleColor }
        SectionLabel { text: "DESKTOP SHORTCUTS" }

        Text {
          width: parent.width
          wrapMode: Text.WordWrap
          textFormat: Text.PlainText
          color: root.dim
          font.family: root.uiFont
          font.pixelSize: Style.font.caption
          lineHeight: 1.45
          text: "Alt+P  Add current article (any browser, selection, or clipboard)\nSuper+Alt+P  Open panel\nSuper+Shift+Alt+P  Add URL from clipboard\nSuper+Ctrl+Alt+P  Open latest newspaper\nSuper+Shift+Ctrl+P  Generate new edition\nConfigurable in ~/.config/hypr/bindings.lua"
        }

        Text {
          width: parent.width
          wrapMode: Text.WordWrap
          textFormat: Text.PlainText
          color: root.dim
          font.family: root.uiFont
          font.pixelSize: Style.font.caption
          lineHeight: 1.4
          text: "Saves stay local. Fetch preview sends one URL to the configured service. Manual and scheduled editions send selected URLs and return a shareable link."
        }

        Item { width: 1; height: Style.space(10) }
      }
    }
  }
}
