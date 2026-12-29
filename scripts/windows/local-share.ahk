#Requires AutoHotkey v2.0
#SingleInstance Force

shareScript := A_ScriptDir "\local-share.ps1"

; Default global shortcut: Ctrl + Alt + X
^!x::RunShare("auto")

; Optional Hyper + X binding when Kanata maps Caps Lock hold to Ctrl+Alt+Win+Shift:
; ^!+#x::RunShare("auto")

RunShare(mode) {
    global shareScript
    if !FileExist(shareScript) {
        MsgBox("Missing helper script: " shareScript, "LocalSend", "Icon!")
        return
    }
    cmd := Format('powershell.exe -NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -STA -File "{1}" -Mode {2}', shareScript, mode)
    Run(cmd, A_ScriptDir, "Hide")
}
