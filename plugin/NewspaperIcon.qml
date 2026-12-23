import QtQuick
import qs.Commons
import qs.Commons as Commons

// Crisp monochrome broadsheet newspaper icon built from pure Qt Quick vector
// primitives (zero Canvas/FBO compositing issues on transparent Wayland bars)
// that instantaneously follows the active Omarchy bar ink color.
Item {
  id: root

  property color inkColor: Commons.Color.bar ? Commons.Color.bar.text : Commons.Color.foreground
  property color dotColor: Commons.Color.accent
  property bool showDot: false
  property real iconSize: Style.space(15)

  implicitWidth: Math.round(iconSize * 1.12)
  implicitHeight: Math.round(iconSize)

  readonly property real u: iconSize / 15.0
  readonly property real stroke: Math.max(1.3, Math.round(1.5 * u * 2) / 2)

  // Main front broadsheet page
  Rectangle {
    id: frontSheet
    x: 0
    y: Math.round(1.0 * root.u)
    width: Math.round(11.5 * root.u)
    height: Math.round(13.0 * root.u)
    radius: Math.max(1, Math.round(1.2 * root.u))
    color: "transparent"
    border.color: root.inkColor
    border.width: root.stroke

    // Masthead top rule
    Rectangle {
      x: Math.round(2.3 * root.u)
      y: Math.round(2.6 * root.u)
      width: Math.round(6.9 * root.u)
      height: Math.max(1.2, Math.round(1.4 * root.u))
      color: root.inkColor
    }

    // Lead image block (left column)
    Rectangle {
      x: Math.round(2.3 * root.u)
      y: Math.round(5.4 * root.u)
      width: Math.round(2.8 * root.u)
      height: Math.round(4.6 * root.u)
      color: root.inkColor
    }

    // Headline / text lines (right column)
    Rectangle {
      x: Math.round(6.2 * root.u)
      y: Math.round(5.7 * root.u)
      width: Math.round(3.0 * root.u)
      height: Math.max(1.1, Math.round(1.2 * root.u))
      color: root.inkColor
    }
    Rectangle {
      x: Math.round(6.2 * root.u)
      y: Math.round(8.4 * root.u)
      width: Math.round(3.0 * root.u)
      height: Math.max(1.1, Math.round(1.2 * root.u))
      color: root.inkColor
    }
  }

  // Folded back sheet on right edge
  Rectangle {
    x: frontSheet.x + frontSheet.width - root.stroke
    y: Math.round(4.0 * root.u)
    width: Math.round(4.0 * root.u)
    height: Math.round(10.0 * root.u)
    radius: Math.max(1, Math.round(1.2 * root.u))
    color: "transparent"
    border.color: root.inkColor
    border.width: root.stroke
  }

  // Subtle accent dot when a new edition is ready
  Rectangle {
    visible: root.showDot
    width: Math.max(4, Math.round(root.iconSize * 0.34))
    height: width
    radius: width / 2
    color: root.dotColor
    anchors.top: parent.top
    anchors.right: parent.right
    anchors.topMargin: -1
    anchors.rightMargin: -2
  }
}
