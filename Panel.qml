import QtQuick
import QtQuick.Controls
import Quickshell
import Quickshell.Io
import qs.Commons
import qs.Ui

Panel {
  id: root
  moduleName: "io.github.paul-paliychuk.portfolio-tracker"
  ipcTarget: "io.github.paul-paliychuk.portfolio-tracker"
  manageIpc: false

  property var anchorItem: null
  property var hostWidget: null
  readonly property var barIdentity: hostWidget || root

  property var snapshot: null
  property var scopes: []
  property int selectedIndex: 0
  property string selectedRange: "1D"
  property string statusMessage: "Waiting for portfolio data"
  property bool refreshing: false
  readonly property var rangeOptions: ["1D", "1W", "1M", "3M", "1Y", "ALL"]

  readonly property var selected: scopes.length > 0 ? scopes[Math.max(0, Math.min(selectedIndex, scopes.length - 1))] : null
  readonly property color foreground: bar ? bar.foreground : Color.foreground
  readonly property color background: bar ? bar.background : Color.background
  readonly property color urgent: bar ? bar.urgent : Color.urgent
  readonly property color dim: Qt.rgba(foreground.r, foreground.g, foreground.b, 0.58)
  readonly property color gainColor: "#63d297"
  readonly property color lossColor: "#ff6b7a"
  readonly property color flatColor: "#8aadf4"
  readonly property color trendColor: selected && Number(selected.dayGain || 0) > 0
    ? gainColor : (selected && Number(selected.dayGain || 0) < 0 ? lossColor : flatColor)
  readonly property var chartPoints: selected && selected.historyRanges
    ? (selected.historyRanges[selectedRange] || []) : (selected ? selected.history || [] : [])
  readonly property real chartChange: chartPoints.length > 1
    ? Number(chartPoints[chartPoints.length - 1].value) - Number(chartPoints[0].value) : 0
  readonly property real chartChangePct: chartPoints.length > 1 && Number(chartPoints[0].value) !== 0
    ? chartChange / Number(chartPoints[0].value) * 100 : 0
  readonly property color chartColor: chartChange > 0 ? gainColor : (chartChange < 0 ? lossColor : flatColor)
  readonly property string fontFamily: bar ? bar.fontFamily : Style.font.family
  readonly property bool privacyMode: settings && settings.privacyMode === true
  readonly property bool showAccountName: settings && settings.showAccountName === true
  readonly property string reportCurrency: snapshot ? String(snapshot.baseCurrency || "") : ""
  readonly property string dataHome: Quickshell.env("XDG_DATA_HOME") || (Quickshell.env("HOME") + "/.local/share")
  readonly property string snapshotPath: dataHome + "/portfolio-tracker/snapshot.json"

  function alpha(color, opacity) {
    return Qt.rgba(color.r, color.g, color.b, opacity)
  }

  function loadSnapshot(payload) {
    try {
      var parsed = JSON.parse(String(payload || "{}"))
      if (Number(parsed.schemaVersion || 0) !== 1) throw new Error("unsupported snapshot")
      var previousId = selected ? selected.id : "all"
      snapshot = parsed
      scopes = [parsed.summary].concat(parsed.accounts || [])
      selectedIndex = 0
      for (var i = 0; i < scopes.length; i++) {
        if (scopes[i].id === previousId) selectedIndex = i
      }
      statusMessage = scopes.length > 0 ? "" : "No accounts configured"
    } catch (error) {
      statusMessage = "Portfolio snapshot is unavailable"
    }
  }

  function reload() {
    snapshotFile.reload()
  }

  function open() {
    reload()
    root.controller.show()
  }

  function close() {
    root.controller.hide()
  }

  function toggle() {
    if (root.opened) root.close()
    else root.open()
  }

  function refresh() {
    if (refreshing || !bar) return
    refreshing = true
    refreshProc.running = true
  }

  function selectScope(index) {
    if (scopes.length === 0) return
    selectedIndex = (index + scopes.length) % scopes.length
  }

  function cycleScope(delta) {
    selectScope(selectedIndex + delta)
  }

  function signed(value, suffix) {
    var amount = Number(value || 0)
    var prefix = amount > 0 ? "+" : ""
    return prefix + amount.toFixed(2) + (suffix || "")
  }

  function money(value, compact) {
    if (privacyMode) return "••••••"
    var amount = Number(value || 0)
    var absolute = Math.abs(amount)
    var shown = amount
    var suffix = ""
    if (compact && absolute >= 1000000) { shown = amount / 1000000; suffix = "M" }
    else if (compact && absolute >= 1000) { shown = amount / 1000; suffix = "K" }
    var sign = shown < 0 ? "−" : ""
    var code = reportCurrency === "" ? "" : reportCurrency + " "
    return sign + code + Math.abs(shown).toLocaleString(Qt.locale(), "f", compact ? 1 : 2) + suffix
  }

  function scopeName(scope, index) {
    if (!scope) return "Portfolio Tracker"
    if (!privacyMode || index === 0 || scope.id === "all") return scope.name
    return "Account " + index
  }

  function signedMoney(value, compact) {
    if (privacyMode) return "••••••"
    var amount = Number(value || 0)
    return (amount > 0 ? "+" : "") + money(amount, compact)
  }

  function rangeSummary() {
    if (!chartPoints || chartPoints.length < 2) return "Collecting history"
    return signedMoney(chartChange, false) + "  " + signed(chartChangePct, "%")
  }

  function chartCaption() {
    if (!chartPoints || chartPoints.length === 0) return selectedRange + " view · collecting history"
    var resolution = ["1D", "1W", "1M"].indexOf(selectedRange) >= 0 ? "5 min" : "daily"
    return selectedRange + " · " + resolution + " · since " + Qt.formatDateTime(new Date(chartPoints[0].date), "MMM d")
  }

  function chartExtreme(maximum) {
    if (!chartPoints || chartPoints.length === 0) return 0
    var result = Number(chartPoints[0].value || 0)
    for (var i = 1; i < chartPoints.length; i++) {
      var value = Number(chartPoints[i].value || 0)
      result = maximum ? Math.max(result, value) : Math.min(result, value)
    }
    return result
  }

  function relativeTime(iso) {
    if (!iso) return "never"
    var seconds = Math.max(0, (Date.now() - new Date(iso).getTime()) / 1000)
    if (seconds < 60) return "just now"
    if (seconds < 3600) return Math.floor(seconds / 60) + "m ago"
    if (seconds < 86400) return Math.floor(seconds / 3600) + "h ago"
    return Math.floor(seconds / 86400) + "d ago"
  }

  function warningText() {
    if (!snapshot || !snapshot.warnings) return ""
    var marketData = snapshot.warnings.marketData || []
    var missingPrices = snapshot.warnings.missingPrices || []
    var missingFx = snapshot.warnings.missingFx || []
    if (marketData.length > 0) return "Market data: " + marketData.join(" · ")
    if (missingPrices.length > 0) return "Missing prices: " + missingPrices.join(", ")
    if (missingFx.length > 0) return "Missing FX: " + missingFx.join(", ")
    return ""
  }

  Component.onCompleted: {
    var configuredRange = settings && settings.defaultRange ? String(settings.defaultRange) : "1D"
    selectedRange = rangeOptions.indexOf(configuredRange) >= 0 ? configuredRange : "1D"
    reload()
  }
  onOpenedChanged: if (opened) reload()

  FileView {
    id: snapshotFile
    path: root.snapshotPath
    watchChanges: true
    printErrors: false
    onFileChanged: reload()
    onLoaded: root.loadSnapshot(text())
    onLoadFailed: root.statusMessage = "Run portfolio init to get started"
  }

  Timer {
    interval: 30000
    running: true
    repeat: true
    onTriggered: root.reload()
  }

  Process {
    id: refreshProc
    command: ["portfolio", "refresh"]
    stdout: StdioCollector { waitForEnd: true }
    stderr: StdioCollector { id: refreshErrors; waitForEnd: true }
    onExited: function(exitCode) {
      root.refreshing = false
      if (exitCode === 0) root.reload()
      else root.statusMessage = String(refreshErrors.text || "Price refresh failed").trim()
    }
  }

  KeyboardPanel {
    id: panel
    anchorItem: root.anchorItem
    owner: root.barIdentity
    bar: root.bar
    open: root.opened
    contentWidth: panel.fittedContentWidth(Style.space(440))
    contentHeight: panel.fittedContentHeight(content.implicitHeight, Style.space(650))

    Flickable {
      anchors.fill: parent
      contentWidth: width
      contentHeight: content.implicitHeight
      clip: true
      boundsBehavior: Flickable.StopAtBounds
      interactive: contentHeight > height
      ScrollBar.vertical: ScrollBar { policy: ScrollBar.AsNeeded }

      Column {
        id: content
        width: parent.width
        spacing: Style.space(14)

        Item {
          width: parent.width
          implicitHeight: heroColumn.implicitHeight

          Column {
            id: heroColumn
            width: parent.width
            spacing: Style.space(5)

            Row {
              width: parent.width
              spacing: Style.space(8)

              Rectangle {
                width: Style.space(32)
                height: width
                radius: width / 2
                color: root.alpha(root.trendColor, 0.16)
                Text {
                  anchors.centerIn: parent
                  text: root.selected ? root.selected.icon || "◈" : "◈"
                  color: root.trendColor
                  font.family: root.fontFamily
                  font.pixelSize: Style.font.body
                }
              }

              Column {
                width: parent.width - Style.space(40)
                spacing: 1
                Text {
                  text: root.selected ? root.scopeName(root.selected, root.selectedIndex) : "Portfolio Tracker"
                  color: root.foreground
                  font.family: root.fontFamily
                  font.pixelSize: Style.font.body
                  font.bold: true
                }
                Text {
                  text: root.snapshot ? "Updated " + root.relativeTime(root.snapshot.generatedAt) + "  ·  all values in " + root.reportCurrency : root.statusMessage
                  color: root.dim
                  font.family: root.fontFamily
                  font.pixelSize: Style.font.caption
                }
              }
            }

            Text {
              topPadding: Style.space(8)
              text: root.selected ? root.money(root.selected.value, false) : "—"
              color: root.foreground
              font.family: root.fontFamily
              font.pixelSize: Style.font.display
              font.bold: true
            }

            Row {
              spacing: Style.space(12)
              Text {
                text: root.selected ? root.signed(root.selected.dayGainPct, "% today") : "—"
                color: root.trendColor
                font.family: root.fontFamily
                font.pixelSize: Style.font.bodySmall
                font.bold: true
              }
              Text {
                text: root.selected ? root.money(root.selected.dayGain, false) : "—"
                color: root.trendColor
                font.family: root.fontFamily
                font.pixelSize: Style.font.bodySmall
              }
              Text {
                text: root.selected ? root.signed(root.selected.totalGainPct, "% all-time") : "—"
                color: root.dim
                font.family: root.fontFamily
                font.pixelSize: Style.font.bodySmall
              }
            }
          }
        }

        Row {
          width: parent.width

          Column {
            width: parent.width - rangePerformance.width
            spacing: 1
            Text {
              text: "PORTFOLIO VALUE · " + root.reportCurrency
              color: root.dim
              font.family: root.fontFamily
              font.pixelSize: Style.font.caption
              font.bold: true
            }
            Text {
              text: root.chartCaption()
              color: root.dim
              font.family: root.fontFamily
              font.pixelSize: Style.font.caption
            }
          }

          Text {
            id: rangePerformance
            text: root.rangeSummary()
            color: root.chartColor
            font.family: root.fontFamily
            font.pixelSize: Style.font.bodySmall
            font.bold: true
          }
        }

        Rectangle {
          width: parent.width
          height: Style.space(112)
          radius: Style.cornerRadius
          color: root.alpha(root.chartColor, 0.055)
          border.width: 1
          border.color: root.alpha(root.chartColor, 0.20)

          Item {
            id: chartAxis
            anchors.left: parent.left
            anchors.top: parent.top
            anchors.bottom: parent.bottom
            anchors.margins: Style.space(8)
            width: Math.max(axisMaximum.implicitWidth, axisMinimum.implicitWidth) + Style.space(8)

            Text {
              id: axisMaximum
              anchors.left: parent.left
              anchors.top: parent.top
              text: root.money(root.chartExtreme(true), true)
              color: root.dim
              font.family: root.fontFamily
              font.pixelSize: Style.font.caption
            }
            Text {
              id: axisMinimum
              anchors.left: parent.left
              anchors.bottom: parent.bottom
              text: root.money(root.chartExtreme(false), true)
              color: root.dim
              font.family: root.fontFamily
              font.pixelSize: Style.font.caption
            }
          }

          Sparkline {
            anchors.left: chartAxis.right
            anchors.right: parent.right
            anchors.top: parent.top
            anchors.bottom: parent.bottom
            anchors.margins: Style.space(8)
            points: root.chartPoints
            lineColor: root.chartColor
            trackColor: root.alpha(root.foreground, 0.10)
          }
        }

        Row {
          width: parent.width
          spacing: Style.space(5)

          Repeater {
            model: root.rangeOptions
            Rectangle {
              required property string modelData
              implicitWidth: rangeLabel.implicitWidth + Style.space(14)
              implicitHeight: Style.space(26)
              radius: height / 2
              color: modelData === root.selectedRange
                ? root.alpha(root.chartColor, 0.20)
                : root.alpha(root.foreground, rangeMouse.containsMouse ? 0.09 : 0.04)
              border.width: modelData === root.selectedRange ? 1 : 0
              border.color: root.alpha(root.chartColor, 0.45)

              Text {
                id: rangeLabel
                anchors.centerIn: parent
                text: modelData
                color: modelData === root.selectedRange ? root.foreground : root.dim
                font.family: root.fontFamily
                font.pixelSize: Style.font.caption
                font.bold: modelData === root.selectedRange
              }
              MouseArea {
                id: rangeMouse
                anchors.fill: parent
                hoverEnabled: true
                onClicked: root.selectedRange = modelData
              }
            }
          }
        }

        Flickable {
          width: parent.width
          height: tabs.implicitHeight
          contentWidth: tabs.implicitWidth
          contentHeight: height
          clip: true
          flickableDirection: Flickable.HorizontalFlick

          Row {
            id: tabs
            spacing: Style.space(6)

            Repeater {
              model: root.scopes
              Rectangle {
                required property var modelData
                required property int index
                implicitWidth: tabLabel.implicitWidth + Style.space(18)
                implicitHeight: Style.space(28)
                radius: height / 2
                color: index === root.selectedIndex ? root.alpha(root.foreground, 0.16) : root.alpha(root.foreground, tabMouse.containsMouse ? 0.09 : 0.04)
                border.width: index === root.selectedIndex ? 1 : 0
                border.color: root.alpha(root.foreground, 0.25)
                Text {
                  id: tabLabel
                  anchors.centerIn: parent
                  text: root.scopeName(modelData, index)
                  color: index === root.selectedIndex ? root.foreground : root.dim
                  font.family: root.fontFamily
                  font.pixelSize: Style.font.caption
                  font.bold: index === root.selectedIndex
                }
                MouseArea {
                  id: tabMouse
                  anchors.fill: parent
                  hoverEnabled: true
                  onClicked: root.selectScope(index)
                }
              }
            }
          }
        }

        Rectangle { width: parent.width; height: 1; color: root.alpha(root.foreground, 0.10) }

        Row {
          width: parent.width
          spacing: Style.space(8)
          MetricCard {
            width: (parent.width - parent.spacing * 2) / 3
            label: "TODAY · " + root.reportCurrency
            value: root.selected ? root.money(root.selected.dayGain, true) : "—"
            accent: root.trendColor
          }
          MetricCard {
            width: (parent.width - parent.spacing * 2) / 3
            label: "TOTAL P/L · " + root.reportCurrency
            value: root.selected ? root.money(root.selected.totalGain, true) : "—"
            accent: root.selected && Number(root.selected.totalGain || 0) < 0 ? root.lossColor : root.gainColor
          }
          MetricCard {
            width: (parent.width - parent.spacing * 2) / 3
            label: "POSITIONS"
            value: root.selected ? String((root.selected.positions || []).length) : "0"
            accent: root.flatColor
          }
        }

        Text {
          text: "ALLOCATION · MARKET VALUE IN " + root.reportCurrency
          color: root.dim
          font.family: root.fontFamily
          font.pixelSize: Style.font.caption
          font.bold: true
        }

        Column {
          width: parent.width
          spacing: Style.space(8)

          Repeater {
            model: root.selected ? (root.selected.positions || []).slice(0, 8) : []

            PositionRow {
              required property var modelData
              width: parent.width
              position: modelData
            }
          }

          Text {
            visible: root.selected && (root.selected.positions || []).length === 0
            width: parent.width
            text: root.statusMessage || "No holdings in this account yet"
            color: root.dim
            font.family: root.fontFamily
            font.pixelSize: Style.font.bodySmall
            horizontalAlignment: Text.AlignHCenter
            topPadding: Style.space(14)
            bottomPadding: Style.space(14)
          }
        }

        Rectangle {
          visible: root.warningText() !== ""
          width: parent.width
          implicitHeight: warningLabel.implicitHeight + Style.space(16)
          radius: Style.cornerRadius
          color: root.alpha(root.urgent, 0.10)
          border.width: 1
          border.color: root.alpha(root.urgent, 0.28)
          Text {
            id: warningLabel
            anchors.left: parent.left
            anchors.right: parent.right
            anchors.verticalCenter: parent.verticalCenter
            anchors.margins: Style.space(8)
            text: root.warningText()
            color: root.dim
            font.family: root.fontFamily
            font.pixelSize: Style.font.caption
            wrapMode: Text.WordWrap
          }
        }

        Row {
          width: parent.width
          spacing: Style.space(8)

          Text {
            width: parent.width - refreshButton.width - parent.spacing
            text: root.privacyMode
              ? "Privacy mode · amounts and account names hidden"
              : ((root.snapshot && root.snapshot.historySource && root.snapshot.historySource.provider === "yahoo")
                  ? "Yahoo Finance · unofficial · values in " + root.reportCurrency
                  : "Local/custom data · values in " + root.reportCurrency)
            color: root.dim
            font.family: root.fontFamily
            font.pixelSize: Style.font.caption
            elide: Text.ElideRight
          }

          Rectangle {
            id: refreshButton
            implicitWidth: refreshText.implicitWidth + Style.space(14)
            implicitHeight: Style.space(26)
            radius: height / 2
            color: root.alpha(root.foreground, refreshMouse.containsMouse ? 0.14 : 0.07)
            Text {
              id: refreshText
              anchors.centerIn: parent
              text: root.refreshing ? "Refreshing…" : "Refresh"
              color: root.foreground
              font.family: root.fontFamily
              font.pixelSize: Style.font.caption
            }
            MouseArea {
              id: refreshMouse
              anchors.fill: parent
              hoverEnabled: true
              enabled: !root.refreshing
              onClicked: root.refresh()
            }
          }
        }
      }
    }
  }

  component MetricCard: Rectangle {
    id: card
    property string label: ""
    property string value: ""
    property color accent: root.flatColor
    implicitHeight: Style.space(62)
    radius: Style.cornerRadius
    color: root.alpha(accent, 0.08)
    border.width: 1
    border.color: root.alpha(accent, 0.18)
    Column {
      anchors.centerIn: parent
      spacing: Style.space(3)
      Text {
        anchors.horizontalCenter: parent.horizontalCenter
        text: card.label
        color: root.dim
        font.family: root.fontFamily
        font.pixelSize: Style.font.caption
        font.bold: true
      }
      Text {
        anchors.horizontalCenter: parent.horizontalCenter
        text: card.value
        color: card.accent
        font.family: root.fontFamily
        font.pixelSize: Style.font.body
        font.bold: true
      }
    }
  }

  component PositionRow: Rectangle {
    id: row
    property var position: null
    readonly property color changeColor: position && Number(position.dayGain || 0) < 0
      ? root.lossColor : root.gainColor
    implicitHeight: Style.space(64)
    radius: Style.cornerRadius
    color: root.alpha(changeColor, 0.035)
    border.width: 1
    border.color: root.alpha(changeColor, 0.13)

    Text {
      id: symbol
      anchors.left: parent.left
      anchors.top: parent.top
      anchors.leftMargin: Style.space(10)
      anchors.topMargin: Style.space(8)
      text: row.position ? row.position.symbol : ""
      color: root.foreground
      font.family: root.fontFamily
      font.pixelSize: Style.font.bodySmall
      font.bold: true
    }
    Text {
      id: instrumentName
      anchors.left: symbol.right
      anchors.right: value.left
      anchors.verticalCenter: symbol.verticalCenter
      anchors.leftMargin: Style.space(8)
      anchors.rightMargin: Style.space(12)
      text: row.position ? row.position.name || "" : ""
      color: root.dim
      font.family: root.fontFamily
      font.pixelSize: Style.font.caption
      elide: Text.ElideRight
    }
    Text {
      id: value
      anchors.right: parent.right
      anchors.top: parent.top
      anchors.rightMargin: Style.space(10)
      anchors.topMargin: Style.space(8)
      text: row.position ? root.money(row.position.marketValue, true) : ""
      color: root.foreground
      font.family: root.fontFamily
      font.pixelSize: Style.font.bodySmall
      font.bold: true
    }
    Text {
      id: allocation
      anchors.left: parent.left
      anchors.top: symbol.bottom
      anchors.leftMargin: Style.space(10)
      anchors.topMargin: Style.space(7)
      text: row.position ? Number(row.position.weightPct || 0).toFixed(1) + "% allocation" : ""
      color: root.dim
      font.family: root.fontFamily
      font.pixelSize: Style.font.caption
    }
    Text {
      id: today
      anchors.right: parent.right
      anchors.verticalCenter: allocation.verticalCenter
      anchors.rightMargin: Style.space(10)
      text: row.position ? "Today  " + root.signedMoney(row.position.dayGain || 0, true) : ""
      color: row.changeColor
      font.family: root.fontFamily
      font.pixelSize: Style.font.caption
      font.bold: true
    }
    Rectangle {
      anchors.left: parent.left
      anchors.right: parent.right
      anchors.bottom: parent.bottom
      anchors.leftMargin: Style.space(10)
      anchors.rightMargin: Style.space(10)
      anchors.bottomMargin: Style.space(9)
      height: Style.space(5)
      radius: height / 2
      color: root.alpha(root.foreground, 0.08)
      Rectangle {
        width: parent.width * Math.max(0, Math.min(1, Number(row.position ? row.position.weightPct || 0 : 0) / 100))
        height: parent.height
        radius: parent.radius
        color: row.changeColor
        Behavior on width { NumberAnimation { duration: 220; easing.type: Easing.OutCubic } }
      }
    }
  }

  component Sparkline: Canvas {
    id: chart
    property var points: []
    property color lineColor: root.flatColor
    property color trackColor: root.alpha(root.foreground, 0.08)
    property int hoveredIndex: -1
    readonly property var hoveredPoint: hoveredIndex >= 0 && hoveredIndex < points.length ? points[hoveredIndex] : null
    onPointsChanged: { hoveredIndex = -1; requestPaint() }
    onHoveredIndexChanged: requestPaint()
    onLineColorChanged: requestPaint()
    onWidthChanged: requestPaint()
    onHeightChanged: requestPaint()
    onPaint: {
      var context = getContext("2d")
      context.clearRect(0, 0, width, height)
      context.strokeStyle = trackColor
      context.lineWidth = 1
      for (var grid = 1; grid < 4; grid++) {
        var gridY = grid * height / 4
        context.beginPath()
        context.moveTo(0, gridY)
        context.lineTo(width, gridY)
        context.stroke()
      }

      if (!points || points.length === 0) return
      var values = []
      for (var i = 0; i < points.length; i++) values.push(Number(points[i].value || 0))
      if (values.length === 1) values.unshift(values[0])
      var minimum = Math.min.apply(Math, values)
      var maximum = Math.max.apply(Math, values)
      var span = Math.max(1, maximum - minimum)
      var padding = Style.space(10)
      var coordinates = []
      for (var point = 0; point < values.length; point++) {
        coordinates.push({
          x: point * width / Math.max(1, values.length - 1),
          y: height - padding - ((values[point] - minimum) / span) * (height - padding * 2)
        })
      }

      context.fillStyle = root.alpha(lineColor, 0.14)
      context.beginPath()
      context.moveTo(coordinates[0].x, height - padding)
      for (var fillPoint = 0; fillPoint < coordinates.length; fillPoint++) {
        context.lineTo(coordinates[fillPoint].x, coordinates[fillPoint].y)
      }
      context.lineTo(coordinates[coordinates.length - 1].x, height - padding)
      context.closePath()
      context.fill()

      context.lineWidth = 3
      context.lineCap = "round"
      context.lineJoin = "round"
      for (var j = 1; j < coordinates.length; j++) {
        context.strokeStyle = values[j] >= values[j - 1] ? root.gainColor : root.lossColor
        context.beginPath()
        context.moveTo(coordinates[j - 1].x, coordinates[j - 1].y)
        context.lineTo(coordinates[j].x, coordinates[j].y)
        context.stroke()
      }

      var markers = coordinates.length <= 40 ? coordinates : [coordinates[0], coordinates[coordinates.length - 1]]
      for (var marker = 0; marker < markers.length; marker++) {
        var markerIndex = coordinates.length <= 40 ? marker : (marker === 0 ? 0 : coordinates.length - 1)
        context.fillStyle = markerIndex === 0
          ? lineColor
          : (values[markerIndex] >= values[markerIndex - 1] ? root.gainColor : root.lossColor)
        context.beginPath()
        context.arc(markers[marker].x, markers[marker].y, 3.5, 0, Math.PI * 2)
        context.fill()
      }

      if (hoveredIndex >= 0 && hoveredIndex < coordinates.length) {
        var hovered = coordinates[hoveredIndex]
        context.strokeStyle = root.alpha(root.foreground, 0.42)
        context.lineWidth = 1
        context.beginPath()
        context.moveTo(hovered.x, 0)
        context.lineTo(hovered.x, height)
        context.stroke()
        context.fillStyle = root.background
        context.beginPath()
        context.arc(hovered.x, hovered.y, 6, 0, Math.PI * 2)
        context.fill()
        context.strokeStyle = lineColor
        context.lineWidth = 3
        context.stroke()
      }
    }


    Rectangle {
      visible: chart.hoveredPoint !== null
      z: 4
      x: Math.max(0, Math.min(chart.width - width, chartMouse.mouseX - width / 2))
      y: Style.space(3)
      implicitWidth: hoverLabel.implicitWidth + Style.space(14)
      implicitHeight: hoverLabel.implicitHeight + Style.space(8)
      radius: height / 2
      color: root.background
      border.width: 1
      border.color: root.alpha(chart.lineColor, 0.55)

      Text {
        id: hoverLabel
        anchors.centerIn: parent
        text: chart.hoveredPoint
          ? root.money(chart.hoveredPoint.value, false) + " · "
            + Qt.formatDateTime(new Date(chart.hoveredPoint.date), root.selectedRange === "1D" ? "h:mm AP" : "MMM d")
          : ""
        color: root.foreground
        font.family: root.fontFamily
        font.pixelSize: Style.font.caption
        font.bold: true
      }
    }

    MouseArea {
      id: chartMouse
      anchors.fill: parent
      z: 5
      hoverEnabled: true
      acceptedButtons: Qt.NoButton
      onPositionChanged: function(mouse) {
        if (!chart.points || chart.points.length === 0 || width <= 0) {
          chart.hoveredIndex = -1
          return
        }
        chart.hoveredIndex = Math.max(0, Math.min(chart.points.length - 1,
          Math.round(mouse.x / width * (chart.points.length - 1))))
      }
      onExited: chart.hoveredIndex = -1
    }
  }
}
