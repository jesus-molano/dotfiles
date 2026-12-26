if status is-interactive
    function __dotfiles_notify_long_command --on-event fish_postexec --description "Notify when a long command finishes outside a focused terminal"
        set -l exit_code $status

        set -q CMD_DURATION; or return 0
        test "$CMD_DURATION" -ge 15000 2>/dev/null; or return 0
        command -q desktop-notify; or return 0
        set -q argv[1]; or return 0

        set -l raw (string trim -- "$argv[1]")
        test -n "$raw"; or return 0

        set -l tokens (string split -n ' ' -- (string replace -ra '\s+' ' ' -- "$raw"))
        set -l cmd ""
        set -l in_wrapper 0
        for tok in $tokens
            if string match -qr '^[A-Za-z_][A-Za-z0-9_]*=' -- "$tok"
                continue
            end
            switch $tok
                case sudo pkexec env command builtin exec time
                    set in_wrapper 1
                    continue
            end
            if test "$in_wrapper" -eq 1; and string match -q -- '-*' "$tok"
                continue
            end
            set cmd (path basename -- "$tok")
            break
        end

        switch "$cmd"
            case nvim vim vi nano micro less more man btop htop top y yazi \
                lazygit lg zellij tmux ssh claude codex agy t3 ai watch tail \
                journalctl fzf tv fish bash zsh python python3 node iex psql \
                sqlite3 mpv
                return 0
        end

        # Skip alerting when the terminal window already has Hyprland focus.
        if test -n "$HYPRLAND_INSTANCE_SIGNATURE"; and command -q hyprctl; and command -q jq
            set -l active_class (hyprctl activewindow -j 2>/dev/null | jq -r '.class // ""' 2>/dev/null)
            switch "$active_class"
                case ghostty com.mitchellh.ghostty kitty Alacritty konsole
                    return 0
            end
        end

        set -l summary (string replace -ra '\s+' ' ' -- "$raw" | string sub -l 80)
        set -l secs (math --scale=0 "$CMD_DURATION / 1000")
        set -l state "OK"
        if test "$exit_code" -ne 0
            set state "Error $exit_code"
        end

        command desktop-notify "Terminal ($state · "$secs"s)" "$summary" >/dev/null 2>&1 &
        set -l notify_pid $last_pid
        test -n "$notify_pid"; and disown $notify_pid 2>/dev/null; or true
    end
end
