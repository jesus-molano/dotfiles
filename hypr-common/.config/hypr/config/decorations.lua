-- Look and feel configuration

hl.config({
    general = {
        gaps_in = 3,
        gaps_out = 8,
        border_size = 2,
        extend_border_grab_area = 10,
        resize_on_border = true,
        col = {
            active_border = {
                colors = { CACHYLGREEN, CACHYDGREEN },
                angle = 45,
            },
            inactive_border = CACHYGRAY,
        },
    },
    group = {
        -- Global in Hyprland: lets Alt+Shift+A (and moves into any workspace with
        -- a solitary unlocked group) merge directly into tabs.
        group_on_movetoworkspace = true,
        col = {
            border_active = CACHYLBLUE,
            border_inactive = CACHYGRAY,
            border_locked_active = CACHYDBLUE,
            border_locked_inactive = CACHYGRAY,
        },
        groupbar = {
            disable_when_only = true,
            font_size = 11,
            height = 20,
            indicator_height = 3,
            render_titles = true,
            gradients = true,
            rounding = 6,
            gradient_rounding = 6,
            gaps_in = 4,
            gaps_out = 4,
            col = {
                active = CACHYLGREEN,
                inactive = CACHYGRAY,
                locked_active = CACHYDBLUE,
                locked_inactive = CACHYGRAY,
            },
        },
    },
    decoration = {
        dim_special = 0.3,
        rounding = 10,
        active_opacity = 0.95,
        inactive_opacity = 0.85,
        fullscreen_opacity = 1,
        shadow = {
            enabled = true,
            range = 14,
            render_power = 3,
            color = "rgba(090a0d88)",
            color_inactive = "rgba(090a0d44)",
        },
        blur = {
            enabled = true,
            size = 5,
            passes = 2,
            new_optimizations = true,
            vibrancy = 0.2,
            vibrancy_darkness = 0.2,
            popups = true,
            special = true,
        },
    },
})

hl.layer_rule({
    name = "noctalia",
    match = {
        namespace = "^noctalia-(bar-.+|notification|dock|panel|attached-panel|osd|window-switcher)$",
    },
    no_anim = true,
    ignore_alpha = 0.5,
    blur = true,
    blur_popups = true,
})
