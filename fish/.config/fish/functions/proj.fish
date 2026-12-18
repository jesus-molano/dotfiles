function proj --description "Quick project switcher with fzf"
    set -l open_session 0
    if test (count $argv) -gt 0; and contains -- "$argv[1]" -s --session
        set open_session 1
        set argv $argv[2..-1]
    end

    set -l search_dirs "$HOME/projects" "$HOME/work" "$HOME/.dotfiles"
    set -l target ""

    # Direct match via zoxide or explicit directory
    if test (count $argv) -gt 0
        if test (count $argv) -eq 1; and test -d "$argv[1]"
            set target "$argv[1]"
        else if command -q zoxide
            set -l match (zoxide query -- $argv 2>/dev/null)
            if test -n "$match"
                set target "$match"
            end
        end
        if test -z "$target"
            echo "Project not found: $argv" >&2
            return 1
        end
    else
        set -l existing_dirs
        for dir in $search_dirs
            test -d $dir; and set -a existing_dirs $dir
        end

        if test (count $existing_dirs) -eq 0
            echo "No project directories found"
            return 1
        end

        set target (find $existing_dirs -maxdepth 4 -name '.git' \( -type d -o -type f \) 2>/dev/null | \
            string replace -r '/\.git$' '' | sort -u | \
            fzf --prompt="Project > " --preview="ls --color=always -la {}" --height=40%)
        test -n "$target"; or return 0
    end

    if test "$open_session" -eq 1
        if not command -q project-session
            echo "project-session no está disponible en PATH" >&2
            return 127
        end
        project-session resume "$target"
    else
        cd "$target"
        echo " $target"
    end
end
