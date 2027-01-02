function ai --description "Run the active AI provider CLI in the current directory"
    set -l bin claude
    if command -q ai-provider
        set -l active (ai-provider get 2>/dev/null)
        set -l resolved (ai-provider cli 2>/dev/null)
        if test -z "$resolved"
            if test "$active" = grokbot
                echo "Grok Bot no tiene CLI; usa hypr-grokbot o Hyper+W para abrir la app." >&2
            else
                echo "No se pudo resolver el CLI del proveedor IA activo" >&2
            end
            return 2
        end
        set bin "$resolved"
    end

    if not command -q "$bin"
        echo "No se encuentra el binario $bin" >&2
        return 127
    end

    command "$bin" $argv
end
