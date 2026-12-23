import QtQuick
import Quickshell
import Quickshell.Io
import qs.Commons
import qs.Commons as Commons
import qs.Ui

BarWidget {
  id: root
  moduleName: "vedant.the-internet-print"

  // Optional test override properties (usable with `omarchy agent look plugin --set ...`)
  property int previewCount: -1
  property bool previewUnread: false

  function injectPanel() {
    var target = panelLoader.item
    if (!target) return
    if ("bar" in target) target.bar = root.bar
    if ("settings" in target) target.settings = root.settings
    if ("anchorItem" in target) target.anchorItem = button
    if ("hostWidget" in target) target.hostWidget = root
  }

  readonly property bool opened: panelLoader.item ? panelLoader.item.opened === true : false
  readonly property bool popoutSwitchClosing: panelLoader.item ? panelLoader.item.popoutSwitchClosing === true : false
  readonly property int articleCount: previewCount >= 0 ? previewCount : (panelLoader.item ? panelLoader.item.totalCount : 0)
  readonly property int readingMinutes: panelLoader.item ? panelLoader.item.allReadingMin : 0
  readonly property bool hasUnreadEdition: previewUnread || (panelLoader.item ? panelLoader.item.hasUnreadEdition === true : false)
  readonly property bool showBarCount: panelLoader.item ? panelLoader.item.showBarCount : Boolean(root.setting("showBarCount", true))
  readonly property string latestStatus: panelLoader.item ? panelLoader.item.latestEditionStatus : ""
  readonly property color inkColor: button.foreground !== undefined
    ? button.foreground
    : ((Commons.Color.bar && Commons.Color.bar.text !== undefined)
      ? Commons.Color.bar.text
      : Commons.Color.foreground)
  readonly property string fontFamily: bar ? bar.fontFamily : Style.font.family

  function buildTooltip() {
    var lines = []
    if (articleCount > 0) {
      lines.push(articleCount + (articleCount === 1 ? " article" : " articles") + " · " + readingMinutes + " min read")
    } else {
      lines.push("Your newspaper starts here")
    }
    if (latestStatus !== "") {
      lines.push(latestStatus)
    } else {
      lines.push("Click to open · Right-click for settings")
    }
    return "The Internet Print\n" + lines.join("\n")
  }

  function open() { if (panelLoader.item) panelLoader.item.open() }
  function close() { if (panelLoader.item) panelLoader.item.close() }
  function closeForPopoutSwitch() { if (panelLoader.item) panelLoader.item.closeForPopoutSwitch() }
  function togglePanel() { if (panelLoader.item) panelLoader.item.toggle() }
  function openSettings() { if (panelLoader.item) panelLoader.item.openSettings() }
  function openGuide() { if (panelLoader.item) panelLoader.item.openGuide() }

  implicitWidth: button.implicitWidth
  implicitHeight: button.implicitHeight
  onBarChanged: injectPanel()
  onSettingsChanged: injectPanel()

  Loader {
    id: panelLoader
    active: true
    visible: false
    source: Qt.resolvedUrl("Panel.qml")
    onLoaded: { root.injectPanel(); Qt.callLater(root.injectPanel) }
  }

  IpcHandler {
    target: "vedant.the-internet-print"
    function open(): void { root.open() }
    function close(): void { root.close() }
    function show(): void { root.open() }
    function hide(): void { root.close() }
    function toggle(): void { root.togglePanel() }
    function settings(): void { root.openSettings() }
    function guide(): void { root.openGuide() }
    function refresh(): string { if (panelLoader.item) panelLoader.item.refresh(); return "ok" }
    function addClipboard(): string { if (panelLoader.item) panelLoader.item.addFromClipboard(); return "ok" }
  }

  WidgetButton {
    id: button
    anchors.fill: parent
    bar: root.bar
    text: ""
    hasVisualContent: true
    fixedWidth: barRow.implicitWidth + Style.space(14)
    active: root.opened
    horizontalMargin: 5
    tooltipText: root.buildTooltip()

    onPressed: function(mouseButton) {
      if (mouseButton === Qt.RightButton) {
        root.openSettings()
      } else if (mouseButton === Qt.MiddleButton) {
        if (panelLoader.item) panelLoader.item.refresh()
      } else {
        root.togglePanel()
      }
    }

    Row {
      id: barRow
      anchors.centerIn: parent
      spacing: Style.space(5)

      NewspaperIcon {
        anchors.verticalCenter: parent.verticalCenter
        inkColor: root.inkColor
        dotColor: Commons.Color.accent
        showDot: root.hasUnreadEdition
        iconSize: Style.space(15)
      }

      Text {
        visible: root.showBarCount && root.articleCount > 0
        anchors.verticalCenter: parent.verticalCenter
        text: String(root.articleCount)
        textFormat: Text.PlainText
        color: root.inkColor
        font.family: root.fontFamily
        font.pixelSize: Style.font.caption
        font.weight: Font.Medium
      }
    }
  }
}
