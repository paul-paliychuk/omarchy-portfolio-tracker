import QtQuick
import Quickshell
import qs.Commons
import qs.Ui

BarWidget {
  id: root
  moduleName: "io.github.paul-paliychuk.portfolio-tracker"

  readonly property var panel: panelLoader.item
  readonly property var selected: panel ? panel.selected : null
  readonly property string statusMessage: panel ? panel.statusMessage : "Waiting for portfolio data"
  readonly property color foreground: bar ? bar.foreground : Color.foreground
  readonly property color dim: Qt.rgba(foreground.r, foreground.g, foreground.b, 0.58)
  readonly property color trendColor: panel ? panel.trendColor : Color.accent
  readonly property bool showAccountName: setting("showAccountName", false) === true
  readonly property bool privacyMode: setting("privacyMode", false) === true
  readonly property bool opened: panel ? panel.opened === true : false
  readonly property bool popoutSwitchClosing: panel ? panel.popoutSwitchClosing === true : false
  // The pill itself communicates the open state; suppress the bar host's
  // additional underline so the two treatments do not stack.
  readonly property real openPanelIndicatorWidth: 0.01
  readonly property real openPanelIndicatorHeight: 0.01
  readonly property real pillHeight: Style.space(20)

  implicitWidth: pill.implicitWidth
  implicitHeight: root.bar ? root.bar.barSize : Style.space(26)

  function alpha(color, opacity) {
    return Qt.rgba(color.r, color.g, color.b, opacity)
  }

  function signed(value, suffix) {
    var amount = Number(value || 0)
    return (amount > 0 ? "+" : "") + amount.toFixed(2) + (suffix || "")
  }

  function injectPanel() {
    var target = panelLoader.item
    if (!target) return
    if ("bar" in target) target.bar = root.bar
    if ("settings" in target) target.settings = root.settings
    if ("anchorItem" in target) target.anchorItem = pill
    if ("hostWidget" in target) target.hostWidget = root
  }

  function open() {
    if (panel && panel.open) panel.open()
  }

  function close() {
    if (panel && panel.close) panel.close()
  }

  function togglePanel() {
    if (panel && panel.toggle) panel.toggle()
  }

  function refresh() {
    if (panel && panel.refresh) panel.refresh()
  }

  function cycleScope(delta) {
    if (panel && panel.cycleScope) panel.cycleScope(delta)
  }

  function closeForPopoutSwitch() {
    if (panel && panel.closeForPopoutSwitch) panel.closeForPopoutSwitch()
  }

  onBarChanged: injectPanel()
  onSettingsChanged: injectPanel()

  Loader {
    id: panelLoader
    active: true
    source: Qt.resolvedUrl("Panel.qml")
    visible: false
    onLoaded: {
      root.injectPanel()
      Qt.callLater(root.injectPanel)
    }
  }

  Rectangle {
    id: pill
    anchors.verticalCenter: parent.verticalCenter
    width: implicitWidth
    height: implicitHeight
    implicitWidth: root.vertical ? (root.bar ? root.bar.barSize : Style.bar.iconSlot) : pillRow.implicitWidth + Style.space(14)
    implicitHeight: root.vertical
      ? (root.bar ? root.bar.barSize : Style.space(26))
      : root.pillHeight
    radius: height / 2
    color: root.alpha(root.trendColor, pillMouse.containsMouse || root.opened ? 0.24 : 0.13)
    border.width: 0

    Behavior on color { ColorAnimation { duration: 160 } }

    Row {
      id: pillRow
      anchors.centerIn: parent
      anchors.verticalCenterOffset: Style.space(1)
      spacing: Style.space(5)

      Text {
        text: !root.selected ? "◇" : (Number(root.selected.dayGain || 0) > 0 ? "↗" : (Number(root.selected.dayGain || 0) < 0 ? "↘" : "◆"))
        color: root.trendColor
        font.family: root.bar ? root.bar.fontFamily : Style.font.family
        font.pixelSize: Style.font.body
        font.bold: true
      }

      Text {
        visible: !root.vertical
        text: root.statusMessage !== "" ? "Portfolio" : root.signed(root.selected ? root.selected.dayGainPct : 0, "%")
        color: root.foreground
        font.family: root.bar ? root.bar.fontFamily : Style.font.family
        font.pixelSize: Style.font.caption
        font.bold: true
      }

      Text {
        visible: !root.vertical && root.showAccountName && root.selected !== null
        text: root.selected ? "· " + (root.privacyMode && root.panel ? root.panel.scopeName(root.selected, root.panel.selectedIndex) : root.selected.name) : ""
        color: root.dim
        font.family: root.bar ? root.bar.fontFamily : Style.font.family
        font.pixelSize: Style.font.caption
      }
    }

    MouseArea {
      id: pillMouse
      anchors.fill: parent
      hoverEnabled: true
      acceptedButtons: Qt.LeftButton | Qt.MiddleButton | Qt.RightButton
      onClicked: function(mouse) {
        if (mouse.button === Qt.MiddleButton) root.refresh()
        else if (mouse.button === Qt.RightButton) root.cycleScope(1)
        else root.togglePanel()
      }
      onEntered: if (root.bar) root.bar.showTooltip(
        pill,
        root.selected
          ? (root.privacyMode && root.panel ? root.panel.scopeName(root.selected, root.panel.selectedIndex) : root.selected.name)
            + " · " + root.signed(root.selected.dayGainPct, "% today")
            + " · " + (root.panel ? root.panel.reportCurrency : "")
          : root.statusMessage
      )
      onExited: if (root.bar) root.bar.hideTooltip(pill)
      onWheel: function(wheel) { root.cycleScope(wheel.angleDelta.y > 0 ? -1 : 1) }
    }
  }
}
