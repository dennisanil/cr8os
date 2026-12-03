// CR8OS login splash: logo and name on midnight, shown while Plasma starts.
import QtQuick

Rectangle {
    id: root
    color: "#0E1116"

    property int stage

    Column {
        anchors.centerIn: parent
        spacing: 20

        Image {
            anchors.horizontalCenter: parent.horizontalCenter
            source: "file:///usr/share/pixmaps/cr8os-logo.svg"
            sourceSize.width: 128
            sourceSize.height: 128
            opacity: 0.6 + 0.4 * Math.min(root.stage, 6) / 6
            Behavior on opacity { NumberAnimation { duration: 400 } }
        }

        Text {
            anchors.horizontalCenter: parent.horizontalCenter
            text: "Built to Cr8."
            color: "#8A94A6"
            font.pixelSize: 18
        }
    }
}
