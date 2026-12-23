import QtQuick
import QtQuick.Controls
import qs.Commons
import qs.Commons as Commons
import qs.Ui

// Broadsheet-styled first-run Reader's Guide & Keybinds modal.
// Teaches new installers the universal Alt+P workflow and lets `omarchy plugin add`
// users wire up Hyprland shortcuts in one click.
Item {
  id: root

  property color foreground: Commons.Color.foreground
  property color background: Commons.Color.popups.background
  property color accent: Commons.Color.accent
  property string uiFont: Style.font.family
  property string mastheadFamily: "serif"
  property string serifFamily: "Georgia"
  property bool shortcutsInstalled: false
  property string warning: ""
  property bool installingShortcuts: false
  property bool isFirstRun: true

  signal installShortcutsRequested()
  signal finishRequested()

  function alpha(c, a) { return Qt.rgba(c.r, c.g, c.b, a) }
  readonly property color dim: alpha(foreground, 0.65)
  readonly property color hairline: alpha(foreground, 0.16)
  readonly property color strongRule: alpha(foreground, 0.72)

  readonly property var shortcuts: [
    { keys: "Alt + P", title: "Add current article", desc: "Grabs the active tab from any browser, or a selected/copied URL anywhere on Omarchy." },
    { keys: "Super + Alt + P", title: "Open The Internet Print", desc: "Toggle this broadsheet panel from anywhere." },
    { keys: "Super + Shift + Alt + P", title: "Add from clipboard", desc: "Queue one or more copied URLs directly." },
    { keys: "Super + Ctrl + Alt + P", title: "Open latest newspaper", desc: "Jump straight to your most recent edition." },
    { keys: "Super + Shift + Ctrl + P", title: "Generate new edition", desc: "Typeset your collected articles immediately." }
  ]

  Column {
    anchors.fill: parent
    spacing: Style.space(10)

    // Masthead header
    Column {
      width: parent.width
      spacing: Style.space(3)

      Text {
        width: parent.width
        horizontalAlignment: Text.AlignHCenter
        text: "The Internet Print"
        textFormat: Text.PlainText
        color: root.foreground
        font.family: root.mastheadFamily
        font.pixelSize: Style.space(25)
      }

      Text {
        width: parent.width
        horizontalAlignment: Text.AlignHCenter
        text: "READER'S GUIDE & KEYBINDS"
        textFormat: Text.PlainText
        color: root.dim
        font.family: root.uiFont
        font.pixelSize: Style.font.caption
        font.letterSpacing: 1.2
        font.weight: Font.DemiBold
      }

      Item { width: 1; height: Style.space(2) }
      Rectangle { width: parent.width; height: 2; color: root.strongRule }
      Rectangle { width: parent.width; height: 1; color: root.hairline }
    }

    Text {
      width: parent.width
      wrapMode: Text.WordWrap
      textFormat: Text.PlainText
      horizontalAlignment: Text.AlignHCenter
      color: root.foreground
      font.family: root.serifFamily
      font.pixelSize: Style.space(13.5)
      font.italic: true
      lineHeight: 1.3
      text: "See something interesting. Press Alt+P.\nRead it in tomorrow's newspaper — no extension needed."
    }

    Rectangle { width: parent.width; height: 1; color: root.hairline }

    // Keybinds table
    Flickable {
      width: parent.width
      height: Math.max(Style.space(220), parent.height - Style.space(245))
      contentWidth: width
      contentHeight: keysCol.implicitHeight
      clip: true
      boundsBehavior: Flickable.StopAtBounds
      interactive: contentHeight > height
      ScrollBar.vertical: ScrollBar { policy: ScrollBar.AsNeeded }

      Column {
        id: keysCol
        width: parent.width
        spacing: 0

        Repeater {
          model: root.shortcuts

          delegate: Item {
            id: kRow
            required property var modelData
            required property int index

            width: keysCol.width
            readonly property real bodyH: kTitle.implicitHeight + kDesc.implicitHeight + Style.space(1)
            implicitHeight: Math.max(bodyH, kBadge.height) + Style.space(10)
            height: implicitHeight

            // Highlight the primary Alt+P row subtly
            Rectangle {
              visible: kRow.index === 0
              anchors.fill: parent
              color: root.alpha(root.accent, 0.08)
            }

            Rectangle {
              visible: kRow.index === 0
              anchors.left: parent.left
              anchors.top: parent.top
              anchors.bottom: parent.bottom
              width: 2
              color: root.accent
            }

            Rectangle {
              id: kBadge
              anchors.left: parent.left
              anchors.leftMargin: kRow.index === 0 ? Style.space(8) : Style.space(2)
              anchors.verticalCenter: parent.verticalCenter
              width: Math.max(Style.space(138), kKeyText.implicitWidth + Style.space(12))
              height: kKeyText.implicitHeight + Style.space(8)
              color: kRow.index === 0 ? root.foreground : root.alpha(root.foreground, 0.08)
              border.color: kRow.index === 0 ? root.foreground : root.hairline
              border.width: 1

              Text {
                id: kKeyText
                anchors.centerIn: parent
                text: kRow.modelData.keys
                textFormat: Text.PlainText
                color: kRow.index === 0 ? root.background : root.foreground
                font.family: root.uiFont
                font.pixelSize: Style.font.caption
                font.weight: Font.DemiBold
              }
            }

            Item {
              anchors.left: kBadge.right
              anchors.leftMargin: Style.space(10)
              anchors.right: parent.right
              anchors.rightMargin: Style.space(4)
              anchors.verticalCenter: parent.verticalCenter
              height: kRow.bodyH

              Text {
                id: kTitle
                anchors.left: parent.left
                anchors.right: parent.right
                anchors.top: parent.top
                text: kRow.modelData.title
                textFormat: Text.PlainText
                elide: Text.ElideRight
                color: root.foreground
                font.family: root.serifFamily
                font.pixelSize: Style.space(13)
                font.weight: Font.DemiBold
              }

              Text {
                id: kDesc
                anchors.left: parent.left
                anchors.right: parent.right
                anchors.top: kTitle.bottom
                anchors.topMargin: Style.space(2)
                text: kRow.modelData.desc
                textFormat: Text.PlainText
                wrapMode: Text.WordWrap
                color: root.dim
                font.family: root.uiFont
                font.pixelSize: Style.space(10.5)
                lineHeight: 1.25
              }
            }

            Rectangle {
              visible: kRow.index < root.shortcuts.length - 1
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

    Rectangle { width: parent.width; height: 1; color: root.hairline }

    // One-click shortcut setup bar (for `omarchy plugin add` installers)
    Item {
      width: parent.width
      implicitHeight: Style.space(30)

      Text {
        anchors.left: parent.left
        anchors.right: installBtn.visible ? installBtn.left : parent.right
        anchors.rightMargin: Style.space(8)
        anchors.verticalCenter: parent.verticalCenter
        text: root.warning || (root.shortcutsInstalled
          ? "✓ Hyprland shortcuts active (~/.config/hypr/bindings.lua)"
          : "Enable universal Alt+P & Hyprland shortcuts now?")
        textFormat: Text.PlainText
        elide: Text.ElideRight
        color: root.shortcutsInstalled ? root.dim : root.foreground
        font.family: root.uiFont
        font.pixelSize: Style.font.caption
      }

      Button {
        id: installBtn
        visible: !root.shortcutsInstalled
        anchors.right: parent.right
        anchors.verticalCenter: parent.verticalCenter
        text: root.installingShortcuts ? "Installing…" : "Install shortcuts"
        enabled: !root.installingShortcuts
        bordered: true
        selected: true
        foreground: root.foreground
        fontFamily: root.uiFont
        fontSize: Style.font.caption
        horizontalPadding: Style.space(10)
        verticalPadding: Style.space(4)
        onClicked: root.installShortcutsRequested()
      }
    }

    // Primary dismissal button
    Rectangle {
      width: parent.width
      height: Style.space(36)
      color: startHover.containsMouse ? root.alpha(root.foreground, 0.88) : root.foreground

      Text {
        anchors.centerIn: parent
        text: root.isFirstRun ? "Got it — start collecting" : "Close guide"
        textFormat: Text.PlainText
        color: root.background
        font.family: root.uiFont
        font.pixelSize: Style.font.bodySmall
        font.weight: Font.DemiBold
        font.letterSpacing: 0.3
      }

      MouseArea {
        id: startHover
        anchors.fill: parent
        hoverEnabled: true
        cursorShape: Qt.PointingHandCursor
        onClicked: root.finishRequested()
      }
    }

    Text {
      width: parent.width
      horizontalAlignment: Text.AlignHCenter
      text: "Panel keys: 1-4 tabs · ↑/↓ navigate · Space select · V clipboard · G generate · ? guide"
      textFormat: Text.PlainText
      elide: Text.ElideRight
      color: root.dim
      font.family: root.uiFont
      font.pixelSize: Style.space(10)
    }
  }
}
