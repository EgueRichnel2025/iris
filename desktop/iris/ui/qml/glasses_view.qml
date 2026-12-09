import QtQuick
import QtQuick3D
import QtQuick3D.AssetUtils

Item {
    id: root
    width: 1280
    height: 720

    property url frameSource: ""
    property url modelSource: ""
    property vector3d facePosition: Qt.vector3d(0, 0, -30)
    property quaternion faceRotation: Qt.quaternion(1, 0, 0, 0)
    property bool hasFace: false
    property bool glassesEnabled: false
    property real modelScale: 88.76
    property real cameraFov: 67.4
    property vector2d principalPoint: Qt.vector2d(0.5, 0.5)
    property bool modelLoaded: glassesModel.status === RuntimeLoader.Success
    property string modelError: glassesModel.errorString

    Image {
        id: cameraImage
        anchors.fill: parent
        source: root.frameSource
        fillMode: Image.PreserveAspectFit
        cache: false
        asynchronous: false
    }

    View3D {
        x: (cameraImage.width - width) / 2 + (root.principalPoint.x - 0.5) * width
        y: (cameraImage.height - height) / 2 + (root.principalPoint.y - 0.5) * height
        width: cameraImage.paintedWidth
        height: cameraImage.paintedHeight
        environment: SceneEnvironment { backgroundMode: SceneEnvironment.Transparent }
        camera: PerspectiveCamera {
            position: Qt.vector3d(0, 0, 0)
            fieldOfView: root.cameraFov
            clipNear: 0.1
            clipFar: 300
        }
        DirectionalLight {
            eulerRotation: Qt.vector3d(-20, -20, 0)
            brightness: 1.0
        }

        RuntimeLoader {
            id: glassesModel
            source: root.modelSource
            position: root.facePosition
            rotation: root.faceRotation
            scale: Qt.vector3d(root.modelScale, root.modelScale, root.modelScale)
            visible: root.glassesEnabled && root.hasFace && status === RuntimeLoader.Success
        }
    }
}
