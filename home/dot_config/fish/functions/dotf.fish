function dotf --description "Manage the Chezmoi-based dotfiles host"
    set -l bin "$HOME/.local/bin/dotf"
    if test -x "$bin"
        command "$bin" $argv
        return $status
    end
    set -l repo_bin "$HOME/.dotfiles/home/dot_local/bin/executable_dotf"
    if test -x "$repo_bin"
        command "$repo_bin" $argv
        return $status
    end
    echo "dotf binary not found at $bin or $repo_bin" >&2
    return 1
end
