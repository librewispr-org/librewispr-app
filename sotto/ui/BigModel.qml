import QtQuick
import Sotto

// The button for the one large model, and what to say where it's missing. Notes, rewriting and answers all use the same, and nobody should think that each of them needs a download of its own.
Btn {
    readonly property var model: rewrites.model
    readonly property string needs: model.trouble || (model.busy ? "The download for it is on its way" + (model.waits ? ". " + model.waits : "") + "." : model.possible ? "Needs one more download, the same one for notes, rewriting and answers." : "Needs a larger model, on a server or with an API key.")
    enabled: !model.busy; text: model.busy ? Math.floor(model.share * 100) + "%" : model.possible ? "Download, " + model.size : "Open Models"
    onClicked: model.possible ? rewrites.fetch() : hub.openPage("models")
}
