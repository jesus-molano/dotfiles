-- Window rules wiki https://wiki.hypr.land/Configuring/Basics/Window-Rules/

-- Generic floating position
hl.window_rule({ match = { float = true }, center = true, persistent_size = true })

-- Picture-in-Picture
hl.window_rule({
    match             = { title = "^([Pp]icture[-\\s]?[Ii]n[-\\s]?[Pp]icture)(.*)$" },
    float             = true,
    keep_aspect_ratio = true,
    size              = { "max(monitor_w, monitor_h)*0.25", "min(monitor_w, monitor_h)*0.25" },
    pin               = true,
})

-- Apps
hl.window_rule({ match = { class = "^(.*[Cc]alc.*)$" }, float = true, size = { "max(monitor_w, monitor_h)*0.17", "min(monitor_w, monitor_h)*0.43" } })
hl.window_rule({ match = { class = "^(org\\.kde\\.keditfiletype)$" }, float = true })
hl.window_rule({ match = { class = "^(org\\.kde\\.ark)$" }, size = { "max(monitor_w, monitor_h)*0.40", "min(monitor_w, monitor_h)*0.40" } })
hl.window_rule({ match = { class = "^(.*satty.*)$", title = "^(Satty)$" }, min_size = { "max(monitor_w, monitor_h)*0.35", "min(monitor_w, monitor_h)*0.35" }, float = true })
hl.window_rule({ match = { class = "^(dev\\.)?(noctalia\\.Noctalia(\\.Settings)?)$" }, float = true, size = { "monitor_w*0.70", "monitor_h*0.70" } })
hl.window_rule({
    name = "route-antigravity-to-background",
    match = { initial_class = "^antigravity-app$" },
    workspace = "special:ai silent",
})
hl.window_rule({
    name = "route-codex-to-background",
    match = { initial_class = "^codex-desktop$" },
    workspace = "special:ai silent",
})
hl.window_rule({
    name = "route-claude-to-background",
    match = { initial_class = "^com\\.anthropic\\.Claude$" },
    workspace = "special:ai silent",
})
hl.window_rule({
    name = "route-t3code-to-background",
    match = { initial_class = "^com\\.t3tools\\.T3Code$" },
    workspace = "special:ai silent",
})
hl.window_rule({
    name = "route-grokbot-to-background",
    match = { initial_class = "^grok-bot$" },
    workspace = "special:ai silent",
})
hl.window_rule({
    name = "demo-studio-webcam-overlay",
    match = { initial_class = "^(demo-studio-webcam)$" },
    float = true,
    keep_aspect_ratio = true,
    size = { 360, 202 },
    move = "monitor_w-380 monitor_h-222",
    pin = true,
})
hl.window_rule({
    name = "route-spotify-to-music",
    match = { initial_class = "^[Ss]potify$" },
    workspace = tostring(MUSIC_WORKSPACE or 3) .. " silent",
})
hl.window_rule({
    name = "route-youtube-music-to-music",
    match = { initial_class = "^com\\.github\\.th-ch\\.youtube-music$" },
    workspace = tostring(MUSIC_WORKSPACE or 3) .. " silent",
})
hl.window_rule({
    name = "route-whatsapp-web-to-chat",
    match = { initial_class = "^((brave|chrome|chromium)-web\\.whatsapp\\.com__-.*|WebApp-WhatsApp.*)$" },
    workspace = tostring(CHAT_WORKSPACE or 4),
})

-- Opacity Overrides
local terminals = "^(kitty|ghostty|com\\.mitchellh\\.ghostty|[Kk]onsole|Alacritty|gnome-terminal|xfce[0-9]?-terminal)$"

hl.window_rule({ match = { class = "^(brave-browser|chromium|firefox|[Gg]oogle-chrome|zen)$" }, opacity = "1.0 override" })
hl.window_rule({ match = { class = "^(antigravity|antigravity-app|Antigravity|com\\.anthropic\\.Claude|codex-desktop|com\\.t3tools\\.T3Code|grok-bot|code|codium)$" }, opacity = "1.0 override" })
hl.window_rule({ match = { class = terminals }, opacity = "1.0 override" }) -- Override opacity in favor of terminal settings for opacity. If your terminal doesn't support transparency, you can remove this rule.
hl.window_rule({ match = { class = "^(org.kde.haruna|.*plex.*|org\\.kde\\.gwenview|.*vlc.*)$" }, opacity = "1.0 override" })

-- Float Utility Windows
local floatApps = {
    { class = "^(qt[56]ct|nwg-look)$" },
    { class = "^(org.pulseaudio.pavucontrol|blueman-manager|nm-applet|nm-connection-editor)$" },
    { title = "^(Winetricks.*|Protontricks.*)$" },
}
for _, m in ipairs(floatApps) do hl.window_rule({ match = m, float = true }) end

-- Blood Suite panels and native windows
hl.window_rule({
    name = "blood-suite-floating-panels",
    match = { initial_class = "^(agent-hub|cachy-cockpit|keybinds|context-deck|clip-vault|desk-pad)$" },
    float = true,
    opacity = "1.0 override",
})
hl.window_rule({
    name = "blood-suite-crisp-windows",
    match = { initial_class = "^(dotf-studio|blood-type)$" },
    opacity = "1.0 override",
})

-- Float Common Modals
local modalMatches = {
    { title = "^(Open|Authentication Required|Add Folder to Workspace|Choose Files|Save As|Confirm to replace files|File Operation Progress)$" },
    { initial_title = "^(Open File)$" },
    { class = "^([Xx]dg-desktop-portal-gtk)$" },
    { title = "^(File Upload|Choose wallpaper|Library)(.*)$" },
    { class = "^(.*dialog.*)$" },
    { title = "^(.*dialog.*)$" },
    { class = "^(hyprland-share-picker)$"},
}
for _, m in ipairs(modalMatches) do hl.window_rule({ match = m, float = true }) end

-- Ignore maximize requests from all apps. You'll probably like this.
hl.window_rule({
    name  = "suppress-maximize-events",
    match = { class = ".*" },
    suppress_event = "maximize",
})

-- Fix some dragging issues with XWayland
hl.window_rule({
    name  = "fix-xwayland-drags",
    match = {
        class      = "^$",
        title      = "^$",
        xwayland   = true,
        float      = true,
        fullscreen = false,
        pin        = false,
    },
    no_focus = true,
})
