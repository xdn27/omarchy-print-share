import QtQuick
import QtQuick.Layouts
import Quickshell
import qs.Commons
import qs.Commons as Commons
import qs.Ui
import "Model.js" as Model
import "ServiceLink.js" as ServiceLink

BarWidget {
  id: root
  moduleName: "xdn27.print-share"
  implicitWidth: button.implicitWidth
  implicitHeight: button.implicitHeight

  readonly property int maxRows: 8
  property var service: null
  property var status: service ? service.status : Model.parse("")
  property bool popupOpen: false
  readonly property bool busy: service ? service.busy : false
  readonly property bool needsSetup: service !== null && !status.installed
  readonly property string error: service && service.error !== "" ? service.error : (needsSetup ? "setup" : "")
  readonly property bool alert: status.enabled && Model.ALERTS.indexOf(status.condition) !== -1
  readonly property color textColor: Commons.Color.popups.text

  function close() { popupOpen = false }
  function follow(next) { root.service = next }

  onPopupOpenChanged: {
    if (!service) return
    if (popupOpen) service.cardOpened()
    else service.cardClosed()
  }

  Component.onCompleted: ServiceLink.subscribe(follow)
  Component.onDestruction: {
    ServiceLink.unsubscribe(follow)
    if (popupOpen && service) service.cardClosed()
  }

  Commons.Translations { id: strings; directory: Qt.resolvedUrl("i18n") }

  component Label: Text {
    textFormat: Text.PlainText
    color: root.textColor
    font.family: Style.font.family
    font.pixelSize: Style.font.body
    elide: Text.ElideRight
  }

  WidgetButton {
    id: button
    anchors.fill: parent
    bar: root.bar
    text: root.alert ? "󰐬" : (root.status.enabled ? "󰐪" : "󰹝")
    active: root.alert
    dimmed: !root.status.enabled
    tooltipText: root.alert ? strings.t("condition." + root.status.condition)
      : strings.t(root.status.enabled ? "tooltip.on" : "tooltip.off")
    onPressed: root.popupOpen = !root.popupOpen
  }

  PopupCard {
    id: popup
    anchorItem: root
    bar: root.bar
    owner: root
    open: root.popupOpen
    contentWidth: popup.fittedContentWidth(Style.space(320))
    contentHeight: popup.fittedContentHeight(column.implicitHeight)

    ColumnLayout {
      id: column
      width: parent.width
      spacing: Style.space(6)

      RowLayout {
        Layout.fillWidth: true
        Label {
          Layout.fillWidth: true
          text: strings.t("title")
          font.pixelSize: Style.font.subtitle
          font.bold: true
        }
        ToggleSwitch {
          checked: root.status.enabled
          busy: root.busy
          opacity: root.busy ? 0.5 : 1
          foreground: root.textColor
          onToggled: if (root.service) root.service.setEnabled(!root.status.enabled)
        }
      }

      Label {
        Layout.fillWidth: true
        readonly property string conditionText: strings.t("condition." + root.status.condition)
        text: root.status.printer === "" ? conditionText
          : strings.t("printerLine").arg(root.status.printer).arg(conditionText)
        color: root.alert ? Commons.Color.urgent : root.textColor
      }

      Label {
        Layout.fillWidth: true
        wrapMode: Text.Wrap
        font.pixelSize: Style.font.caption
        opacity: root.error === "" ? 0.7 : 1
        color: root.error === "" ? root.textColor : Commons.Color.urgent
        text: root.error !== "" ? strings.t("error." + root.error)
          : strings.t(root.busy ? "hint.busy" : (root.status.enabled ? "hint.on" : "hint.off"))
      }

      Button {
        visible: root.needsSetup
        bordered: true
        text: strings.t("setup")
        foreground: root.textColor
        onClicked: {
          Quickshell.execDetached(["xdg-open", "https://github.com/xdn27/omarchy-print-share#set-up"])
          root.close()
        }
      }

      Button {
        visible: root.status.condition === "paused"
        enabled: !root.busy
        bordered: true
        text: strings.t("resume")
        foreground: root.textColor
        onClicked: if (root.service) root.service.resume()
      }

      RowLayout {
        Layout.fillWidth: true
        ColumnLayout {
          Layout.fillWidth: true
          spacing: 0
          Label { Layout.fillWidth: true; text: strings.t("autostart") }
          Label {
            Layout.fillWidth: true
            wrapMode: Text.Wrap
            font.pixelSize: Style.font.caption
            opacity: 0.7
            text: strings.t(root.status.autostart ? "autostart.on" : "autostart.off")
          }
        }
        ToggleSwitch {
          checked: root.status.autostart
          busy: root.busy
          opacity: root.busy ? 0.5 : 1
          foreground: root.textColor
          onToggled: if (root.service) root.service.setAutostart(!root.status.autostart)
        }
      }

      PanelSeparator { Layout.fillWidth: true; foreground: root.textColor }

      PanelSectionHeader { text: strings.t("queue"); foreground: root.textColor }

      Label {
        visible: root.status.jobs.length === 0
        text: strings.t("queue.empty")
        opacity: 0.7
      }

      Repeater {
        model: root.status.jobs.slice(0, root.maxRows)

        RowLayout {
          required property var modelData
          Layout.fillWidth: true
          spacing: Style.space(8)

          Label { Layout.fillWidth: true; text: modelData.title }
          Label {
            text: strings.t(modelData.state === "printing" ? "job.printing" : "job.waiting")
            font.pixelSize: Style.font.caption
            opacity: 0.7
          }
          PanelActionButton {
            iconText: "󰅖"
            tooltipText: strings.t("job.cancel")
            foreground: root.textColor
            hoverColor: Commons.Color.urgent
            onClicked: if (root.service) root.service.cancel(modelData.id)
          }
        }
      }

      Label {
        readonly property int hidden: root.status.jobs.length - root.maxRows
        visible: hidden > 0
        text: strings.tn("queue.more", hidden).arg(Commons.I18n.formatNumber(hidden))
        opacity: 0.7
      }
    }
  }
}
