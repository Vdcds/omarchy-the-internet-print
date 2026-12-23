import QtQuick
import QtQuick.Controls
import qs.Commons
import qs.Commons as Commons
import qs.Ui

Item {
  id: root

  property var article: null
  property color foreground: Commons.Color.foreground
  property color background: Commons.Color.popups.background
  property color accent: Commons.Color.accent
  property string uiFont: Style.font.family
  property string serifFamily: "Georgia"
  property bool retrying: false

  signal backRequested()
  signal openOriginalRequested(string url)
  signal retryImportRequested(int articleId)
  signal removeRequested(int articleId)

  function alpha(c, a) { return Qt.rgba(c.r, c.g, c.b, a) }
  readonly property color dim: alpha(foreground, 0.62)
  readonly property color ruleColor: alpha(foreground, 0.16)

  readonly property string displayBody: {
    if (!article) return ""
    if (article.kind === "selection" && article.selectionText) return article.selectionText
    if (article.body && article.body.trim() !== "") return article.body
    if (article.summary && article.summary.trim() !== "") return article.summary
    return "Saved locally. Open the original article or request a preview."
  }

  Column {
    id: layout
    anchors.fill: parent
    spacing: Style.space(10)

    // Top bar
    Item {
      width: parent.width
      implicitHeight: Style.space(28)

      Button {
        id: backBtn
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

      Row {
        anchors.right: parent.right
        anchors.verticalCenter: parent.verticalCenter
        spacing: Style.space(6)

        Button {
          visible: !!root.article && String(root.article.url || "").indexOf("http") === 0
          text: root.retrying ? "Importing…" : "Fetch preview"
          enabled: !root.retrying
          foreground: root.foreground
          fontFamily: root.uiFont
          fontSize: Style.font.caption
          horizontalPadding: Style.space(6)
          verticalPadding: Style.space(3)
          onClicked: if (root.article) root.retryImportRequested(root.article.id)
        }

        Button {
          visible: !!root.article && String(root.article.url || "").indexOf("http") === 0
          text: "Open ↗"
          bordered: true
          foreground: root.foreground
          fontFamily: root.uiFont
          fontSize: Style.font.caption
          horizontalPadding: Style.space(8)
          verticalPadding: Style.space(3)
          onClicked: if (root.article) root.openOriginalRequested(root.article.url)
        }
      }
    }

    Rectangle { width: parent.width; height: 1; color: root.ruleColor }

    Text {
      id: disclosure
      visible: !!root.article && String(root.article.url || "").indexOf("http") === 0
      width: parent.width
      text: "Fetch preview sends this URL to your configured MCP service."
      textFormat: Text.PlainText
      wrapMode: Text.WordWrap
      color: root.dim
      font.family: root.uiFont
      font.pixelSize: Style.font.caption
    }

    Flickable {
      width: parent.width
      height: Math.max(Style.space(220), parent.height - y)
      contentWidth: width
      contentHeight: previewCol.implicitHeight
      clip: true
      boundsBehavior: Flickable.StopAtBounds
      ScrollBar.vertical: ScrollBar { policy: ScrollBar.AsNeeded }

      Column {
        id: previewCol
        width: parent.width
        spacing: Style.space(8)

        Text {
          width: parent.width
          text: root.article ? String(root.article.title || "") : ""
          textFormat: Text.PlainText
          wrapMode: Text.WordWrap
          color: root.foreground
          font.family: root.serifFamily
          font.pixelSize: Style.space(18)
          font.weight: Font.DemiBold
          lineHeight: 1.25
        }

        Text {
          width: parent.width
          text: {
            if (!root.article) return ""
            var parts = []
            if (root.article.source) parts.push(root.article.source)
            if (root.article.author) parts.push("by " + root.article.author)
            parts.push((root.article.readingTimeMin || 3) + " min read")
            if (root.article.wordCount > 0) parts.push(root.article.wordCount + " words")
            return parts.join(" · ")
          }
          textFormat: Text.PlainText
          wrapMode: Text.WordWrap
          color: root.dim
          font.family: root.uiFont
          font.pixelSize: Style.font.caption
        }

        // Honest note for selections or paywalled pages
        Rectangle {
          visible: !!root.article && (root.article.kind === "selection" || root.article.extractionStatus === "paywalled" || root.article.extractionStatus === "failed")
          width: parent.width
          implicitHeight: noteText.implicitHeight + Style.space(12)
          color: root.alpha(root.accent, 0.09)
          border.color: root.alpha(root.accent, 0.35)
          border.width: 1

          Text {
            id: noteText
            anchors.left: parent.left; anchors.right: parent.right; anchors.verticalCenter: parent.verticalCenter
            anchors.margins: Style.space(8)
            wrapMode: Text.WordWrap
            textFormat: Text.PlainText
            color: root.foreground
            font.family: root.uiFont
            font.pixelSize: Style.font.caption
            text: {
              if (!root.article) return ""
              if (root.article.kind === "selection") {
                return String(root.article.url || "").indexOf("http") === 0
                  ? "Saved text excerpt (stored locally). When generating a newspaper, The Internet Print API imports public URLs rather than raw selections, so the parent article URL will be used."
                  : "Local-only text selection. The Internet Print API requires public URLs to typeset editions, so this excerpt stays saved locally."
              }
              if (root.article.extractionStatus === "paywalled") {
                return "Paywall or subscriber gate detected. Access restrictions are respected and never bypassed."
              }
              return "Server import did not complete on the last try. Your URL is preserved — try again or open in browser."
            }
          }
        }

        Rectangle { width: parent.width; height: 1; color: root.ruleColor }

        Text {
          width: parent.width
          text: root.displayBody
          textFormat: Text.PlainText
          wrapMode: Text.WordWrap
          color: root.alpha(root.foreground, 0.90)
          font.family: root.serifFamily
          font.pixelSize: Style.space(13.5)
          lineHeight: 1.5
        }

        Rectangle { width: parent.width; height: 1; color: root.ruleColor }

        Text {
          visible: !!root.article && String(root.article.url || "") !== ""
          width: parent.width
          text: root.article ? String(root.article.url || "") : ""
          textFormat: Text.PlainText
          wrapMode: Text.WrapAnywhere
          color: root.dim
          font.family: root.uiFont
          font.pixelSize: Style.font.caption
        }

        Item { width: 1; height: Style.space(8) }
      }
    }
  }
}
